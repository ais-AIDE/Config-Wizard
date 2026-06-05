"""
Archive extractor for Mist AP support bundles.

Mist AP support bundles are tar files (often .tar.bz2 or .tar.gz) that contain:
  - tmp/ap.config  – Go struct text dump of the full EP config (primary source).
                     NOT a JSON file; parsed by APConfigParser._parse_go_struct_text().
  - Hostapd config files per SSID
  - System logs (pace.log, messages, etc.)
  - Version / hardware info

This module safely extracts the archive and locates all relevant config files.
"""
import logging
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# ── candidate paths for the AP config (checked in order, first match wins) ───
# tmp/ap.config is the primary source: it is the live Go struct text dump of
# the full AP config (WLANs, Radios, firmware, country, org/site IDs).
# It is NOT JSON — APConfigParser detects this and uses its Go-struct parser.
_EP_CONFIG_CANDIDATES = [
    "tmp/ap.config",               # Go struct text format  ← primary (tar bundle)
    "ap.config",                   # Go struct text format  ← primary (flat dir)
    "tmp/ep-control/good.config",  # JSON (last cloud push) ← secondary (tar)
    "ep-control/good.config",      # JSON (last cloud push) ← secondary (flat dir)
    "tmp/mist_config.json",
    "tmp/ep_config.json",
    "tmp/config.json",
    "mist/config.json",
    "etc/mist/config.json",
    "etc/mist/ep_config.json",
    "var/mist/config.json",
    "var/log/mist_config.json",
]

# ── candidate dirs for per-SSID hostapd configs ───────────────────────────────
_HOSTAPD_DIRS = [
    "etc/mist/hostapd",
    "etc/hostapd",
    "tmp/hostapd",
]


class ArchiveExtractor:
    """
    Extracts a Mist AP support bundle archive and locates config artefacts.

    Usage::

        extractor = ArchiveExtractor()
        root = extractor.extract("/path/to/bundle.tar.bz2")
        files = extractor.find_config_files()
        # files["ep_config"]       → Path | None
        # files["hostapd_configs"] → list[Path]
        # files["pace_log"]        → Path | None
        # files["syslog"]          → Path | None
        extractor.cleanup()
    """

    def __init__(self) -> None:
        self._tmpdir: Optional[str] = None
        self.extract_dir: Optional[Path] = None

    # ── public interface ──────────────────────────────────────────────────────

    def extract(self, archive_path: str) -> Path:
        """
        Extract *archive_path* to a fresh temporary directory.

        Supports .tar, .tar.gz, .tar.bz2, .tgz archives.
        Raises ValueError on unsafe (path-traversal) members.

        Returns the root of the extracted tree.
        """
        src = Path(archive_path)
        if not src.exists():
            raise FileNotFoundError(f"Archive not found: {src}")

        # If the path is already a directory, use it directly (flat bundle).
        if src.is_dir():
            logger.info("Bundle is a directory, using in-place: %s", src)
            self._tmpdir = None
            self.extract_dir = src
            return self.extract_dir

        self._tmpdir = tempfile.mkdtemp(prefix="mist_ap_replicator_")
        self.extract_dir = Path(self._tmpdir)
        logger.info("Extracting %s → %s", src, self.extract_dir)

        if not tarfile.is_tarfile(src):
            raise ValueError(f"Not a recognised tar archive: {src}")

        with tarfile.open(src, "r:*") as tf:
            self._validate_members(tf)
            try:
                tf.extractall(self.extract_dir, filter="data")
            except TypeError:
                tf.extractall(self.extract_dir)

        logger.info("Extraction complete (%d top-level entries)",
                    len(list(self.extract_dir.iterdir())))
        return self.extract_dir

    def find_config_files(self) -> Dict[str, object]:
        """
        Locate config artefacts within the already-extracted bundle.

        Returns a dict with keys:
          ``ep_config``       – Path to the EP/WLAN configuration JSON, or None
          ``hostapd_configs`` – list[Path] of per-SSID hostapd .conf files
          ``pace_log``        – Path to pace.log, or None
          ``syslog``          – Path to messages / syslog, or None
        """
        if self.extract_dir is None:
            raise RuntimeError("Call extract() before find_config_files()")

        return {
            "ep_config": self._find_ep_config(),
            "hostapd_configs": self._find_hostapd_configs(),
            "pace_log": self._find_file([
                "var/log/pace.log", "var/log/pace.log.0",
                "pacelogs/pace.log", "tmp/pacelogs/pace.log",
                "pace.log",
            ]),
            "syslog": self._find_file([
                "var/log/messages", "var/log/syslog",
                "messages", "tmp/messages",
            ]),
        }

    def list_all_files(self) -> List[Path]:
        """Return every regular file in the extracted tree."""
        if not self.extract_dir:
            return []
        return sorted(f for f in self.extract_dir.rglob("*") if f.is_file())

    def cleanup(self) -> None:
        """Delete the temporary extraction directory."""
        if self._tmpdir and Path(self._tmpdir).exists():
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            logger.info("Cleaned up temp dir: %s", self._tmpdir)
            self._tmpdir = None
            self.extract_dir = None

    # ── internals ─────────────────────────────────────────────────────────────

    @staticmethod
    def _validate_members(tf: tarfile.TarFile) -> None:
        """Reject archives containing absolute paths or path-traversal segments."""
        for member in tf.getmembers():
            p = Path(member.name)
            if p.is_absolute() or ".." in p.parts:
                raise ValueError(
                    f"Unsafe path in archive member: {member.name!r} — aborting."
                )

    def _find_ep_config(self) -> Optional[Path]:
        """
        Return the AP config file from the bundle.

        Priority:
          1. Well-known paths (tmp/ap.config first — Go struct text, not JSON).
          2. Any .json file whose content looks like an EP config.
          3. Any .json with a config-related name (heuristic fallback).
        """
        root = self.extract_dir

        # 1. Check well-known paths first (order matters — ap.config is highest priority)
        for rel in _EP_CONFIG_CANDIDATES:
            candidate = root / rel
            if candidate.is_file():
                logger.info("AP config found at well-known path: %s", candidate)
                return candidate

        # 2. Walk all JSON files and test content via keyword presence
        ep_keys = {"WLANs", "Radios", "Firmware", "ID", "OrgID", "SiteID"}
        for jf in sorted(root.rglob("*.json")):
            score = self._ep_config_score(jf, ep_keys)
            if score >= 3:
                logger.info("EP config identified by content (%d keys): %s", score, jf)
                return jf

        # 3. Heuristic: any JSON whose name contains a config-related keyword
        keywords = ("config", "wlan", "ep", "mist", "wlans")
        for jf in sorted(root.rglob("*.json")):
            if any(kw in jf.name.lower() for kw in keywords):
                logger.warning("Using heuristic JSON fallback: %s", jf)
                return jf

        logger.warning("No AP config file found in bundle.")
        return None

    @staticmethod
    def _ep_config_score(path: Path, keys: set) -> int:
        """Return how many EP-config keys appear in a JSON file."""
        import json
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return 0
            return sum(1 for k in keys if k in data)
        except (json.JSONDecodeError, OSError):
            return 0

    def _find_hostapd_configs(self) -> List[Path]:
        """Return all hostapd_*.conf files found in the bundle."""
        root = self.extract_dir
        results: List[Path] = []

        for rel_dir in _HOSTAPD_DIRS:
            d = root / rel_dir
            if d.is_dir():
                found = sorted(d.glob("hostapd*.conf"))
                if found:
                    results.extend(found)
                    logger.info("Found %d hostapd conf(s) in %s", len(found), d)
                    break

        # Fallback: search everywhere
        if not results:
            results = sorted(root.rglob("hostapd*.conf"))
            if results:
                logger.info("Found %d hostapd conf(s) via recursive search", len(results))

        return results

    def _find_file(self, candidates: List[str]) -> Optional[Path]:
        """Return the first existing file from a list of relative paths."""
        for rel in candidates:
            p = self.extract_dir / rel
            if p.is_file():
                return p
        return None
