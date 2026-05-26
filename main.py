#!/usr/bin/env python3
"""
Mist AP Config Replicator — Main CLI
=====================================

Workflow
--------
1. Extract the AP support bundle (tar file).
2. Parse the AP configuration (JSON EP config or hostapd fallback).
3. Validate compatibility with the target org/site.
4. Interactively collect environment-specific secrets.
5. Build Mist Cloud API payloads.
6. Deploy to the target environment (or print a dry-run preview).
7. Compare source vs deployed config.
8. Write an audit report.

Usage
-----
::

    python main.py --bundle /path/to/bundle.tar.bz2 \\
                   --token  <MIST_API_TOKEN>          \\
                   --org-id <ORG_UUID>                 \\
                   --site-id <SITE_UUID>               \\
                   [--region global|eu|gc1]            \\
                   [--dry-run]                         \\
                   [--log-dir ./logs]                  \\
                   [--report]

Environment variables
---------------------
``MIST_API_TOKEN`` — API token (alternative to ``--token``).
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── Module imports ────────────────────────────────────────────────────────────
from parser.archive_extractor import ArchiveExtractor
from parser.ap_config_parser   import APConfigParser
from mapper.config_mapper       import ConfigMapper, compare_configs
from validator.config_validator import ConfigValidator
from prompter.user_prompter     import UserPrompter
from api.mist_client            import MistAPIClient, MistAPIError
from logger.audit_logger        import AuditLogger, generate_report
from utils.wlan_html_report     import generate_html_report
from utils.secrets_template     import generate_template, load_secrets

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("main")

# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mist-ap-replicator",
        description="Replicate a Mist AP configuration from a support bundle "
                    "to a target org/site.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--bundle", "-b",
        required=True,
        metavar="FILE",
        help="Path to the AP support bundle (.tar.bz2, .tar.gz, etc.).",
    )
    p.add_argument(
        "--token", "-t",
        default=None,
        metavar="TOKEN",
        help="Mist API token (or set MIST_API_TOKEN env var).",
    )
    p.add_argument(
        "--org-id", "-o",
        required=True,
        metavar="UUID",
        help="Target organisation UUID.",
    )
    p.add_argument(
        "--site-id", "-s",
        required=False,
        default=None,
        metavar="UUID",
        help="Target site UUID. Required unless --wlan-template is used without site attachment.",
    )
    p.add_argument(
        "--region", "-r",
        default="global",
        choices=["global", "eu", "gc1"],
        help="Mist cloud region (default: global).",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be deployed without making API calls.",
    )
    p.add_argument(
        "--non-interactive",
        action="store_true",
        help="Skip all prompts (useful for CI; secrets must be pre-populated).",
    )
    p.add_argument(
        "--check-radius",
        action="store_true",
        help="TCP-probe RADIUS servers to verify reachability before deploy.",
    )
    p.add_argument(
        "--log-dir",
        default="logs",
        metavar="DIR",
        help="Directory for audit log output (default: logs/).",
    )
    p.add_argument(
        "--report",
        action="store_true",
        help="Print a Markdown report after completion.",
    )
    p.add_argument(
        "--html-report-path",
        default=None,
        metavar="FILE",
        help="Write WLAN HTML feature report to this path (default: temp file).",
    )
    p.add_argument(
        "--dump-parsed",
        action="store_true",
        help="Print the parsed config as JSON and exit (no API calls).",
    )
    p.add_argument(
        "--wlans-only",
        action="store_true",
        help="Only create/update WLANs; skip device-level config push.",
    )
    p.add_argument(
        "--wlan-template",
        default=None,
        metavar="TEMPLATE_NAME",
        help=(
            "Create WLANs inside an org-level WLAN template with this name "
            "instead of directly on the site. "
            "If the template already exists (same name) its WLANs are updated. "
            "Combine with --site-id to also attach the template to that site."
        ),
    )
    p.add_argument(
        "--secrets-file",
        default=None,
        metavar="FILE",
        help="YAML file with RADIUS secrets, PSKs, VLAN IDs, etc. "
             "Generated by --generate-secrets-template.",
    )
    p.add_argument(
        "--generate-secrets-template",
        action="store_true",
        help="Parse the bundle and write a secrets YAML template, then exit.",
    )
    return p


# ─────────────────────────────────────────────────────────────────────────────
# Orchestrator
# ─────────────────────────────────────────────────────────────────────────────

def run(args: argparse.Namespace) -> int:
    """
    Execute the full replication pipeline.

    Returns 0 on success, non-zero on failure.
    """
    _print_preflight_notice()
    audit = AuditLogger(
        log_dir=args.log_dir,
        dry_run=args.dry_run,
    )
    audit.log_session_start(
        source_bundle=args.bundle,
        target_org_id=args.org_id,
        target_site_id=args.site_id,
        region=args.region,
    )

    extractor = ArchiveExtractor()
    try:
        # ── Step 1: Extract ───────────────────────────────────────────────────
        _step("1", "Extracting support bundle …")
        bundle_root = extractor.extract(args.bundle)
        config_files = extractor.find_config_files()
        ep_config_path    = config_files["ep_config"]
        hostapd_paths     = config_files["hostapd_configs"]

        if not ep_config_path and not hostapd_paths:
            logger.error(
                "No configuration files found in bundle. "
                "Available files:\n%s",
                "\n".join(str(f) for f in extractor.list_all_files()[:20]),
            )
            return 1

        # ── Step 2: Parse ─────────────────────────────────────────────────────
        _step("2", "Parsing AP configuration …")
        ap_info = APConfigParser().parse(
            ep_config_path=ep_config_path,
            hostapd_paths=hostapd_paths,
            bundle_root=bundle_root,
        )
        audit.log_parse(
            ap_name=ap_info.ap_name or ap_info.ap_id,
            firmware=ap_info.firmware,
            wlan_count=len(ap_info.enabled_wlans),
        )

        if not ap_info.enabled_wlans:
            logger.error("No enabled WLANs found in the config. Aborting.")
            return 1

        if args.dump_parsed:
            _print_full_detail(ap_info, bundle_root)
            return 0

        if args.generate_secrets_template:
            # Derive output path from bundle name
            base = os.path.splitext(os.path.basename(args.bundle))[0].rstrip(".tar")
            out_path = os.path.join(os.getcwd(), f"{base}_secrets.yaml")
            with open(out_path, "w", encoding="utf-8") as _fh:
                _fh.write(generate_template(ap_info))
            print(f"\n  Secrets template written to: {out_path}")
            print("  Fill in all CHANGE_ME values, then re-run with:")
            print(f"    --secrets-file {out_path}")
            return 0

        _print_summary(ap_info)
        _print_customer_notice(ap_info)

        # ── Load secrets file early ────────────────────────────────────────────
        secrets: Dict[str, Any] = {}
        if args.secrets_file:
            print(f"  Loading secrets from: {args.secrets_file}")
            secrets = load_secrets(args.secrets_file)
            print("  PSK / RADIUS / VLAN values will be taken from the file.")
            secrets_errors = _validate_secrets_completeness(ap_info, secrets)
            if secrets_errors:
                print("\n[SECRETS FILE INCOMPLETE — cannot replicate]")
                for err in secrets_errors:
                    print(f"  ✖  {err}")
                print(
                    "\n  Fix the above in your secrets file and re-run.\n"
                    "  Run with --generate-secrets-template to regenerate "
                    "a fresh template."
                )
                return 1

        # ── Step 2b: Generate WLAN feature report ─────────────────────────────
        # Generated after secrets load so gaps (missing CoA / RadSec) can be shown.
        try:
            report_path = generate_html_report(
                ap_info,
                open_browser=not args.non_interactive,
                secrets=secrets,
                output_path=args.html_report_path,
            )
            print(f"\n  📄 WLAN feature report: {report_path}")
        except Exception as _rpt_exc:
            logger.debug("HTML report generation failed: %s", _rpt_exc)

        # Resolve API token: --token flag → MIST_API_TOKEN env var → masked prompt
        resolved_token: Optional[str] = args.token or os.environ.get("MIST_API_TOKEN") or None
        if not resolved_token:
            print()
            print("  No API token found via --token or MIST_API_TOKEN env var.")
            resolved_token = getpass.getpass("  Mist API token (input hidden): ").strip() or None
            if not resolved_token:
                logger.error("No API token provided. Aborting.")
                return 1

        # ── Step 3: Connect to Mist API & fetch target info ───────────────────
        _step("3", "Connecting to Mist API …")
        client = MistAPIClient(
            api_token=resolved_token,
            org_id=args.org_id,
            site_id=args.site_id,
            region=args.region,
            dry_run=args.dry_run,
        )
        if not args.dry_run:
            _verify_credentials(client)

        target_site    = _safe_get(client.get_site, "site info")
        target_devices = _safe_get(client.get_site_devices, "devices") or []

        # ── Step 4: Validate ──────────────────────────────────────────────────
        _step("4", "Validating compatibility …")
        validator = ConfigValidator(
            source_ap=ap_info,
            target_site_info=target_site or {},
            target_devices=target_devices,
            check_radius_reachability=args.check_radius,
        )
        validation = validator.validate()
        audit.log_validation(
            passed=validation.passed,
            errors=validation.errors,
            warnings=validation.warnings,
        )

        if validation.errors:
            print("\n[VALIDATION ERRORS]")
            for e in validation.errors:
                print(f"  ✗ {e}")
        if validation.warnings:
            print("\n[VALIDATION WARNINGS]")
            for w in validation.warnings:
                print(f"  ⚠ {w}")
        if validation.suggestions:
            print("\n[SUGGESTIONS]")
            for s in validation.suggestions:
                print(f"  💡 {s}")

        if not validation.passed:
            logger.error("Validation failed. Aborting.")
            return 1

        # Pre-fetch source WLAN data in parallel: app_qos for prompter +
        # cloud-only fields (sle_excluded, schedule, hotspot20 operators) for mapper.
        src_apps_by_ssid: Dict[str, Dict] = {}
        src_cloud_extras: Dict[str, Dict[str, Any]] = {}
        src_site_id = getattr(ap_info, "site_id", "")
        if src_site_id:
            wlans_with_id = [(w.ssid, w.wlan_id, w.app_qos_enabled)
                             for w in ap_info.enabled_wlans if w.wlan_id]

            def _fetch_src_wlan(ssid: str, wid: str, has_app_qos: bool):
                return ssid, has_app_qos, _safe_get(
                    lambda w=wid: client.get_wlan_from_site(src_site_id, w),
                    f"source WLAN data for '{ssid}'",
                )

            with ThreadPoolExecutor(max_workers=min(8, len(wlans_with_id) or 1)) as ex:
                futures = {ex.submit(_fetch_src_wlan, ssid, wid, qos)
                           for ssid, wid, qos in wlans_with_id}
                for fut in as_completed(futures):
                    ssid, has_app_qos, src_wlan = fut.result()
                    if not (src_wlan and isinstance(src_wlan, dict)):
                        continue
                    if has_app_qos:
                        apps = (src_wlan.get("app_qos") or {}).get("apps", {})
                        if apps:
                            src_apps_by_ssid[ssid] = apps
                            logger.info("Pre-fetched app_qos.apps for WLAN %r: %s",
                                        ssid, list(apps.keys()))
                    extras: Dict[str, Any] = {}
                    if src_wlan.get("sle_excluded"):
                        extras["sle_excluded"] = True
                    schedule = src_wlan.get("schedule") or {}
                    if schedule.get("enabled") and schedule.get("hours"):
                        extras["schedule"] = schedule
                    operators = (src_wlan.get("hotspot20") or {}).get("operators") or []
                    if operators:
                        extras["hotspot20_operators"] = operators
                    if extras:
                        src_cloud_extras[ssid] = extras

        # ── Step 5: Collect secrets / user inputs ─────────────────────────────
        _step("5", "Collecting deployment-specific inputs …")
        if args.secrets_file and secrets:
            print("  CoA (if present in secrets file) and RadSec will still be prompted if needed.")

        prompter = UserPrompter(non_interactive=args.non_interactive, secrets=secrets)
        user_inputs = prompter.collect(ap_info, src_apps_by_ssid=src_apps_by_ssid)
        mist_edge_inputs = prompter.prompt_mist_edge(
            ap_info.mist_edge_enabled,
            override=secrets.get("mist_edge"),
        )
        user_inputs.update(mist_edge_inputs)

        # Inject cloud-only extras (sle_excluded, schedule, hotspot20 operators)
        # fetched from source API — these aren't present in ap.config.
        for _ssid, _extras in src_cloud_extras.items():
            if _ssid in user_inputs.get("wlans", {}):
                user_inputs["wlans"][_ssid].update(_extras)

        # ── Step 6: Build API payloads ────────────────────────────────────────
        _step("6", "Building API payloads …")
        mapper = ConfigMapper(ap_info=ap_info, user_inputs=user_inputs)
        wlan_payloads = mapper.build_wlan_payloads()

        if not wlan_payloads:
            logger.warning("No WLAN payloads generated. Nothing to deploy.")
            return 0

        if args.dry_run:
            print("\n═══ DRY-RUN: WLAN payloads that would be sent ═══")
            for p in wlan_payloads:
                # Redact secrets before printing
                _print_redacted_payload(p)
            print("═" * 48)

        # ── Step 7: Deploy WLANs ──────────────────────────────────────────────
        _step("7", f"Deploying {len(wlan_payloads)} WLAN(s) …")

        # ── Branch: WLAN Template (org-level) ─────────────────────────────────
        if args.wlan_template:
            return _deploy_as_wlan_template(
                client=client,
                wlan_payloads=wlan_payloads,
                template_name=args.wlan_template,
                attach_site_id=args.site_id,
                ap_info=ap_info,
                audit=audit,
                args=args,
            )

        # ── Branch: Site-level WLANs (default) ────────────────────────────────
        if not args.site_id:
            logger.error("--site-id is required when not using --wlan-template.")
            return 1

        # Check for existing WLANs and prompt the operator
        existing_wlans = _safe_get(client.get_site_wlans, "existing WLANs") or []
        if existing_wlans and not args.non_interactive and not args.dry_run:
            existing_ssids = [w.get("ssid", "?") for w in existing_wlans]
            print(f"\n  ⚠  Target site already has {len(existing_wlans)} WLAN(s): {existing_ssids}")
            print("  1. Add to existing (keep all current WLANs)")
            print("  2. Replace — delete ALL existing WLANs and create fresh")
            print("  3. Abort")
            while True:
                choice = input("  Enter 1–3 [1]: ").strip() or "1"
                if choice in ("1", "2", "3"):
                    break
                print("  Please enter 1, 2, or 3.")
            if choice == "3":
                print("[Aborted by user]")
                return 0
            elif choice == "2":
                print(f"\n  Deleting {len(existing_wlans)} existing WLAN(s)…")

                def _delete_one(ew: Dict[str, Any]):
                    wid = ew.get("id", "")
                    essid = ew.get("ssid", "?")
                    if not wid:
                        return
                    try:
                        client.delete_wlan(wid)
                        print(f"  ✓ Deleted WLAN {essid!r}")
                    except (MistAPIError, ValueError) as exc:
                        print(f"  ✗ Failed to delete WLAN {essid!r}: {exc}")

                with ThreadPoolExecutor(max_workers=min(8, len(existing_wlans))) as ex:
                    list(ex.map(_delete_one, existing_wlans))

        total_errors = 0
        created_wlan_ids: Dict[str, str] = {}  # ssid → wlan_id
        _print_lock = threading.Lock()

        def _deploy_one(payload: Dict[str, Any]):
            ssid      = payload.get("ssid", "")
            auth_type = (payload.get("auth", {}) or {}).get("type", "")
            try:
                result  = client.create_wlan(payload)
                skipped = result is not None and "id" not in result
                wlan_id = (result or {}).get("id", "")
                audit.log_wlan_created(
                    ssid=ssid, wlan_id=wlan_id,
                    auth_type=auth_type, skipped=skipped,
                )
                verb   = "updated" if skipped else "created"
                msg    = f"  ✅ WLAN {ssid!r}: {verb} (id={wlan_id})"
                return ssid, wlan_id, None, msg
            except (MistAPIError, ValueError) as exc:
                logger.error("Failed to create WLAN %r: %s", ssid, exc)
                audit.log_wlan_error(ssid=ssid, error=str(exc))
                return ssid, None, exc, f"  ✗ WLAN {ssid!r}: {exc}"

        # Deploy all WLANs in parallel; preserve printed order by sorting on
        # the original payload index.
        payload_index = {id(p): i for i, p in enumerate(wlan_payloads)}
        results: List = [None] * len(wlan_payloads)

        with ThreadPoolExecutor(max_workers=min(8, len(wlan_payloads))) as ex:
            future_map = {ex.submit(_deploy_one, p): id(p) for p in wlan_payloads}
            for fut in as_completed(future_map):
                idx = payload_index[future_map[fut]]
                results[idx] = fut.result()

        for ssid, wlan_id, exc, msg in results:
            print(msg)
            if exc:
                total_errors += 1
            elif wlan_id:
                created_wlan_ids[ssid] = wlan_id

        # ── Step 7b: Populate site-level PSK entries for private WLANs ──────
        _populate_site_psks(client, ap_info, created_wlan_ids)

        # ── Step 7c: Device config push ───────────────────────────────────────
        if not args.wlans_only and target_devices:
            _push_device_config(client, mapper, target_devices, ap_info, audit)

        # ── Step 8: Compare source vs deployed ───────────────────────────────
        _step("8", "Comparing source vs deployed configuration …")
        deployed_wlans = _safe_get(client.get_site_wlans, "deployed WLANs") or []
        comparison = compare_configs(ap_info, deployed_wlans)
        audit.log_comparison(comparison)
        _print_comparison(comparison)

        # ── Done ──────────────────────────────────────────────────────────────
        audit.log_session_end(
            total_wlans=len(wlan_payloads),
            errors=total_errors,
        )
        print(f"\n✅  Done. {len(wlan_payloads)} WLAN(s) processed, {total_errors} error(s).")
        print(f"📄  Audit log: {audit.log_path}")

        if args.report:
            print("\n" + "=" * 60)
            print(generate_report(str(audit.log_path)))

        return 0 if total_errors == 0 else 1

    except KeyboardInterrupt:
        print("\n[Aborted by user]")
        return 130
    except Exception as exc:  # noqa: BLE001
        logger.exception("Unexpected error: %s", exc)
        return 1
    finally:
        audit.close()
        extractor.cleanup()


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _step(num: str, text: str) -> None:
    print(f"\n[Step {num}] {text}")


def _validate_secrets_completeness(
    ap_info,
    secrets: Dict[str, Any],
) -> List[str]:
    """Return a list of blocking error messages for required-but-missing secrets.

    Only runs when a secrets file was provided.  Checks each enabled WLAN
    against the secrets dict and reports what is missing so the operator can
    fix the file before any API call is made.
    """
    errors: List[str] = []
    has_psk    = bool(secrets.get("psk"))
    has_radius = bool((secrets.get("radius") or {}).get("auth_servers"))
    vlan_cfg   = secrets.get("vlan") or {}
    has_tagged_vlan  = bool(vlan_cfg.get("tagged_id") or vlan_cfg.get("pool_ids"))
    has_dynamic_vlan = bool(vlan_cfg.get("dynamic"))

    for wlan in ap_info.enabled_wlans:
        ssid = wlan.ssid
        # PSK / RPSK default key
        needs_psk = wlan.auth_type.startswith("psk") or wlan.dynamic_psk_enabled
        if needs_psk and not has_psk:
            errors.append(
                f"WLAN '{ssid}': passphrase required but "
                "`psk` is not set in the secrets file."
            )
        # RADIUS authentication
        if wlan.auth_servers and not has_radius:
            errors.append(
                f"WLAN '{ssid}': RADIUS auth servers required but "
                "`radius.auth_servers` is not set in the secrets file."
            )
        # Tagged / pool VLAN (skip native VLAN — ID 0 or 1 only)
        source_vlans = [
            int(v) for v in wlan.vlan_info.vlans if str(v).isdigit()
        ]
        needs_tagged_vlan = bool(source_vlans) and not all(
            vid in (0, 1) for vid in source_vlans
        )
        if needs_tagged_vlan and not has_tagged_vlan:
            errors.append(
                f"WLAN '{ssid}': tagged VLAN ({', '.join(wlan.vlan_info.vlans)}) "
                "required but `vlan.tagged_id` / `vlan.pool_ids` is not set "
                "in the secrets file."
            )
        # Dynamic VLAN (RADIUS-assigned)
        if wlan.vlan_info.dynamic_enabled and not has_dynamic_vlan:
            errors.append(
                f"WLAN '{ssid}': dynamic VLAN (RADIUS-assigned) required but "
                "`vlan.dynamic` is not set in the secrets file."
            )
    return errors


def _verify_credentials(client: MistAPIClient) -> None:
    try:
        me = client.get_self()
        name = me.get("name") or me.get("email") or "unknown"
        logger.info("Authenticated as: %s", name)
        print(f"  ✅ Authenticated as: {name}")
    except MistAPIError as exc:
        logger.error("Authentication failed: %s", exc)
        print(f"  ✗ Authentication failed: {exc}")
        sys.exit(1)


def _safe_get(fn, label: str):
    try:
        return fn()
    except MistAPIError as exc:
        logger.warning("Could not fetch %s: %s", label, exc)
        return None


def _populate_site_psks(
    client: "MistAPIClient",
    ap_info: "APInfo",
    created_wlan_ids: Dict[str, str],
) -> None:
    """
    After WLAN deployment, handle per-user PSK keys:

    - Private WLANs (multi_psk_enabled): create N placeholder site-level PSK
      entries (password1 … passwordN) so the WLAN is functional for testing.
    - Cloud/org-level PSK WLANs (dynamic_psk source=cloud): print a warning
      that org-level PSKs cannot be replicated automatically.
    """
    for wlan in ap_info.enabled_wlans:
        ssid = wlan.ssid

        # ── Org-level cloud PSK WLANs: warn only ─────────────────────────────
        if wlan.dynamic_psk_enabled and wlan.dynamic_psk_source == "cloud":
            print(f"\n  ⚠  WLAN {ssid!r} uses org-level Cloud PSKs (source=cloud).")
            print(      "     Org-level PSKs live in the source org's PSK store and")
            print(      "     cannot be replicated. Add them manually via the Mist UI")
            print(      "     or API at /orgs/{org_id}/psks.")
            continue

        # ── Site-level private WLANs: create placeholder keys ────────────────
        if not wlan.multi_psk_enabled or not wlan.multi_psk_count:
            continue

        count   = wlan.multi_psk_count
        # Derive VLAN: use the first tagged VLAN from the WLAN if available
        vi      = wlan.vlan_info
        vlan_id = int(vi.vlans[0]) if vi.vlans else None

        print(f"\n  🔑 WLAN {ssid!r}: creating {count} placeholder site PSK(s)"
              f"{f' (VLAN {vlan_id})' if vlan_id else ''} …")

        errors = 0
        for i in range(1, count + 1):
            try:
                result = client.create_site_psk(
                    ssid=ssid,
                    name=f"key{i}",
                    passphrase=f"password{i}",
                    vlan_id=vlan_id,
                )
                if result:
                    logger.debug("  PSK key%d created: id=%s", i, result.get("id"))
            except Exception as exc:  # noqa: BLE001
                logger.warning("  PSK key%d failed for %r: %s", i, ssid, exc)
                errors += 1

        if errors:
            print(f"     ⚠  {errors} PSK(s) failed — check logs for details.")
        else:
            print(f"     ✅ {count} PSK(s) created (passphrase: password1 … password{count})")


def _push_device_config(
    client: "MistAPIClient",
    mapper: "ConfigMapper",
    devices,
    ap_info,
    audit: AuditLogger,
) -> None:
    """Push AP-level radio/device config to matched devices."""
    source_mac = ap_info.ap_mac.lower().replace(":", "").replace("-", "")
    matched_device = None

    for dev in devices:
        dev_mac = (dev.get("mac", "") or "").lower().replace(":", "").replace("-", "")
        if source_mac and dev_mac == source_mac:
            matched_device = dev
            break

    if not matched_device:
        logger.info("No exact device MAC match in target site; skipping device config push.")
        return

    device_id = matched_device.get("id", "")
    if not device_id:
        return

    device_payload = mapper.build_device_payload(device_id)
    if not device_payload:
        return

    try:
        client.update_device(device_id, device_payload)
        audit.log_device_updated(device_id, list(device_payload.keys()))
        print(f"  ✅ Device {device_id}: config updated.")
    except MistAPIError as exc:
        logger.warning("Device config push failed for %s: %s", device_id, exc)


def _deploy_as_wlan_template(
    client: "MistAPIClient",
    wlan_payloads: List[Dict[str, Any]],
    template_name: str,
    attach_site_id: Optional[str],
    ap_info,
    audit: AuditLogger,
    args: argparse.Namespace,
) -> int:
    """
    Create (or reuse) an org-level WLAN template and populate it with WLANs.

    If *attach_site_id* is provided the template is also attached to that site.
    Returns 0 on success, 1 if any WLAN creation failed.
    """
    # ── Find or create the template ───────────────────────────────────────────
    print(f"\n  Looking for existing template named {template_name!r} …")
    template_id: Optional[str] = None
    try:
        existing_templates = client.get_org_templates()
        for t in existing_templates:
            if t.get("name") == template_name:
                template_id = t.get("id")
                print(f"  Found existing template: id={template_id}")
                break
    except MistAPIError as exc:
        logger.warning("Could not list org templates: %s", exc)

    if not template_id:
        print(f"  Creating new WLAN template {template_name!r} …")
        try:
            result = client.create_org_template(template_name)
            template_id = (result or {}).get("id")
            if template_id:
                print(f"  ✅ Template created: id={template_id}")
            elif args.dry_run:
                template_id = "dry-run-template-id"
            else:
                logger.error("Template creation returned no ID.")
                return 1
        except MistAPIError as exc:
            logger.error("Failed to create template: %s", exc)
            return 1

    # ── Create WLANs inside the template ─────────────────────────────────────
    print(f"\n  Deploying {len(wlan_payloads)} WLAN(s) into template {template_id} …")
    total_errors = 0
    for payload in wlan_payloads:
        ssid = payload.get("ssid", "")
        auth_type = (payload.get("auth", {}) or {}).get("type", "")
        try:
            result = client.create_template_wlan(template_id, payload)
            wlan_id = (result or {}).get("id", "")
            audit.log_wlan_created(ssid=ssid, wlan_id=wlan_id,
                                   auth_type=auth_type, skipped=False)
            print(f"  ✅ WLAN {ssid!r}: created in template (id={wlan_id})")
        except (MistAPIError, ValueError) as exc:
            logger.error("Failed to create template WLAN %r: %s", ssid, exc)
            audit.log_wlan_error(ssid=ssid, error=str(exc))
            print(f"  ✗ WLAN {ssid!r}: {exc}")
            total_errors += 1

    # ── Optionally attach template to site ────────────────────────────────────
    if attach_site_id and template_id:
        print(f"\n  Attaching template {template_id} to site {attach_site_id} …")
        try:
            client.attach_template_to_site(template_id, attach_site_id)
            if not args.dry_run:
                print(f"  ✅ Template attached to site {attach_site_id}")
            else:
                print(f"  [DRY-RUN] Would attach template to site {attach_site_id}")
        except MistAPIError as exc:
            logger.warning("Could not attach template to site: %s", exc)
            print(f"  ⚠  Could not attach template to site: {exc}")

    audit.log_session_end(total_wlans=len(wlan_payloads), errors=total_errors)
    print(f"\n✅  Done. {len(wlan_payloads)} WLAN(s) processed in template, "
          f"{total_errors} error(s).")
    print(f"📄  Audit log: {audit.log_path}")
    return 0 if total_errors == 0 else 1


def _print_preflight_notice() -> None:
    """Print an upfront checklist of everything the operator will need."""

    def section(title: str) -> None:
        print(f"\n  {'▸'} {title}")
        print("  " + "─" * 54)

    def item(text: str, note: str = "") -> None:
        suffix = f"  \033[2m({note})\033[0m" if note else ""
        print(f"      ✦  {text}{suffix}")

    print()
    print("  ╔══════════════════════════════════════════════════════╗")
    print("  ║       Mist AP Config Replicator — Pre-flight         ║")
    print("  ╚══════════════════════════════════════════════════════╝")
    print()
    print("  Have the following TARGET-environment values ready.")
    print("  Source bundle secrets are NEVER used — you supply all.")

    section("Authentication")
    item("Mist API token for the TARGET org")
    item("Target Org UUID", "--org-id")
    item("Target Site UUID", "--site-id")

    section("EAP / 802.1X WLANs")
    item("RADIUS auth server IP or hostname")
    item("RADIUS auth shared secret")
    item("RADIUS accounting server IP or hostname")
    item("RADIUS accounting shared secret")
    item("NAS Identifier string")
    item("NAS IP Address", "optional")

    section("PSK WLANs")
    item("Wi-Fi passphrase", "min 8 characters")

    section("VLAN")
    item("VLAN mode", "tagged / untagged / dynamic")
    item("VLAN ID(s) for tagged mode")

    section("DNS Destination NAT  (only if enabled in source)")
    item("RADIUS user-group name(s)")
    item("Target DNS IP per group")

    section("App QoS  (only if enabled in source)")
    item("DSCP value per application")
    item("Source subnet per application", "optional")
    item("Destination subnet per application", "optional")

    section("Optional")
    item("RadSec CA certificate / client cert + key")
    item("Mist Edge tunnel", "y/n")

    print()
    print("  ══════════════════════════════════════════════════════")
    print()


def _print_customer_notice(ap_info) -> None:
    """Warn the operator about the customer environment this bundle came from."""
    print("\n" + "!" * 60)
    print("  ⚠  CUSTOMER AP INFORMATION — READ BEFORE PROCEEDING")
    print("!" * 60)
    print(f"  AP Name   : {ap_info.ap_name or ap_info.ap_id or 'unknown'}")
    print(f"  Firmware  : {ap_info.firmware or 'unknown'}")
    print(f"  Org ID    : {ap_info.org_id or 'unknown'}")
    print(f"  Site ID   : {ap_info.site_id or 'unknown'}")
    print()
    print("  This support bundle belongs to a CUSTOMER environment.")
    print("  Secrets from the bundle are NEVER used — you will be")
    print("  asked to supply all credentials for the target env.")
    print("!" * 60 + "\n")


def _print_summary(ap_info) -> None:
    print("\n── Parsed Configuration Summary ──────────────────────")
    print(f"  AP Name    : {ap_info.ap_name or ap_info.ap_id or 'unknown'}")
    print(f"  Model      : {ap_info.ap_model or 'unknown'}")
    print(f"  Firmware   : {ap_info.firmware or 'unknown'}")
    print(f"  WLANs      : {len(ap_info.wlans)} total / {len(ap_info.enabled_wlans)} enabled")
    print(f"  Radios     : {len(ap_info.radios)}")
    print(f"  Mist Edge  : {'Yes' if ap_info.mist_edge_enabled else 'No'}")
    print(f"  Has RADIUS : {'Yes' if ap_info.has_radius else 'No'}")
    print(f"  Has RadSec : {'Yes' if ap_info.has_radsec else 'No'}")
    print(f"  Dyn VLAN   : {'Yes' if ap_info.has_dynamic_vlan else 'No'}")
    if ap_info.parse_warnings:
        for w in ap_info.parse_warnings:
            print(f"  ⚠ Warning: {w}")
    print("── WLANs ─────────────────────────────────────────────")
    for w in ap_info.enabled_wlans:
        tags = []
        if w.auth_servers:  tags.append("RADIUS")
        if w.radsec.is_configured: tags.append("RadSec")
        if w.vlan_info.vlans:      tags.append(f"VLAN={w.vlan_info.vlans[0]}")
        if w.vlan_info.dynamic_enabled: tags.append("DynVLAN")
        tag_str = f"  [{', '.join(tags)}]" if tags else ""
        print(f"  • {w.ssid!r:<30} auth={w.auth_type:<5}{tag_str}")


def _print_full_detail(ap_info, bundle_root=None) -> None:
    """Print a complete human-readable breakdown of all enabled features."""
    import re as _re

    # Try to read raw config text for extra fields (CoA, PMF, MAC auth etc.)
    # Check both extracted-tar layout (tmp/ap.config) and flat-dir layout (ap.config)
    raw_text = ""
    if bundle_root:
        for candidate in (
            "tmp/ap.config",
            "ap.config",
            "tmp/ep-control/good.config",
            "ep-control/good.config",
        ):
            p = bundle_root / candidate
            if p.exists():
                raw_text = p.read_text(errors="replace")
                break

    # Build per-WLAN extra fields from raw text
    raw_extra: Dict[str, Any] = {}
    if raw_text:
        wlan_starts = [m.start() for m in _re.finditer(r'^\s+SSID:', raw_text, _re.M)]
        for i, start in enumerate(wlan_starts):
            end = wlan_starts[i+1] if i+1 < len(wlan_starts) else len(raw_text)
            block = raw_text[start:end]
            ssid_m = _re.search(r'SSID:(\S+)', block)
            if not ssid_m:
                continue

            def _get(pat, b=block):
                m = _re.search(pat, b, _re.M | _re.S)
                return m.group(1).strip() if m else None

            raw_extra[ssid_m.group(1).strip()] = {
                'coa_enabled':     _get(r'COA:\{.*?Enabled:(true|false)'),
                'coa_cloud':       _get(r'COA:\{.*?CloudEnabled:(true|false)'),
                'dot11w_enabled':  _get(r'Dot11w:\{.*?Enabled:(true|false)'),
                'dot11w_required': _get(r'Dot11w:\{.*?Required:(true|false)'),
                'mac_auth':        _get(r'MacAuth:\{.*?Enabled:(true|false)'),
                'acct_interval':   _get(r'Acct_Interim_Interval:(\d+)'),
                'nas_ip':          _get(r'NasIPAddress:(\S+)'),
                'mdid':            _get(r'MDID:(\d+)'),
                'isolation':       _get(r'(?<!\w)Isolation:(true|false)'),
                'net_isolation':   _get(r'NetIsolation:(true|false)'),
                'radius_fallback': _get(r'SessionFallbackEnable:([01])'),
            }

    SEP = "=" * 70
    print(SEP)
    print(f"AP Name   : {ap_info.ap_name or ap_info.ap_id or 'unknown'}")
    print(f"MAC       : {ap_info.ap_mac or 'unknown'}")
    print(f"AP ID     : {ap_info.ap_id or 'unknown'}")
    print(f"Model     : {ap_info.ap_model or 'unknown'}")
    print(f"Firmware  : {ap_info.firmware or 'unknown'}")
    print(f"Country   : {ap_info.country or 'unknown'}")
    print(f"Org ID    : {ap_info.org_id or 'unknown'}")
    print(f"Site ID   : {ap_info.site_id or 'unknown'}")

    print("\n── RADIOS ──────────────────────────────────────────────────────")
    for r in ap_info.radios:
        status = "ENABLED" if not r.disabled else "DISABLED"
        print(f"  {r.band_label:6s}  ch={r.channel:<4}  width={r.width}MHz"
              f"  power={r.power}dBm  [{status}]")

    print(f"\n── WLANS ({len(ap_info.wlans)}) ─────────────────────────────────────────────────")
    for w in ap_info.wlans:
        x = raw_extra.get(w.ssid, {})
        print(f"\n  SSID       : {w.ssid}")
        print(f"  WLAN ID    : {w.wlan_id}")
        print(f"  Enabled    : {w.enabled}   Hidden: {w.hidden}   Bands: {', '.join(w.bands)}")
        print(f"  Auth       : {w.auth_type.upper()}   AKMs: {', '.join(w.akm_types) or 'none'}")
        print(f"  Roaming    : {w.roam_mode}   MDID: {x.get('mdid', '?')}")

        print(f"  VLAN(s)    : {', '.join(w.vlan_info.vlans) or 'none'}")
        if w.vlan_info.dynamic_enabled:
            print(f"  Dyn VLAN   : ENABLED  type={w.vlan_info.dynamic_type}"
                  f"  IDs={w.vlan_info.dynamic_vlan_ids}  default={w.vlan_info.default_vlan_id}")

        if w.auth_servers:
            for s in w.auth_servers:
                print(f"  RADIUS Auth: ENABLED  {s.host}:{s.port}  (secret redacted)")
        else:
            print(f"  RADIUS Auth: none")

        if w.acct_servers:
            interval = x.get('acct_interval', '0')
            for s in w.acct_servers:
                print(f"  RADIUS Acct: ENABLED  {s.host}:{s.port}"
                      f"  interim={interval}s  (secret redacted)")
            if x.get('radius_fallback') == '1':
                print(f"  RADIUS     : session fallback ENABLED")
        else:
            print(f"  RADIUS Acct: none")

        if w.radsec.enabled:
            print(f"  RadSec     : ENABLED  addrs={w.radsec.addrs}")
        else:
            print(f"  RadSec     : disabled")

        if x.get('coa_enabled') == 'true' or x.get('coa_cloud') == 'true':
            print(f"  CoA        : ENABLED  cloud={x.get('coa_cloud')}")
        else:
            print(f"  CoA        : disabled")

        if x.get('dot11w_enabled') == 'true':
            print(f"  PMF/802.11w: ENABLED  required={x.get('dot11w_required')}")
        else:
            print(f"  PMF/802.11w: disabled")

        if x.get('mac_auth') == 'true' or w.mac_auth_enabled:
            print(f"  MAC Auth   : ENABLED")
        else:
            print(f"  MAC Auth   : disabled")

        if x.get('isolation') == 'true':
            print(f"  Isolation  : ENABLED")
        if x.get('net_isolation') == 'true':
            print(f"  Net Iso    : ENABLED")

        nas = x.get('nas_ip', '::')
        if nas and nas not in ('::', ''):
            print(f"  NAS IP     : {nas}")

        rl = w.rate_limit
        if any(rl.values()):
            print(f"  Rate Limit : wlan_up={rl['wlan_up']} wlan_down={rl['wlan_down']}"
                  f" client_up={rl['client_up']} client_down={rl['client_down']} kbps")

    print("\n── MIST EDGE ───────────────────────────────────────────────────")
    print(f"  Enabled : {ap_info.mist_edge_enabled}"
          f"   Cluster: {ap_info.mist_edge_cluster or 'N/A'}")

    if ap_info.parse_warnings:
        print("\n── WARNINGS ────────────────────────────────────────────────────")
        for warn in ap_info.parse_warnings:
            print(f"  ! {warn}")
    print(SEP)


def _print_comparison(comparison: Dict[str, Any]) -> None:
    print("\n── Config Comparison (source vs deployed) ────────────")
    if comparison["matched"]:
        print(f"  Matched  : {comparison['matched']}")
    if comparison["missing"]:
        print(f"  Missing  : {comparison['missing']}")
    if comparison["extra"]:
        print(f"  Extra    : {comparison['extra']}")
    print("─" * 54)


def _print_redacted_payload(payload: Dict[str, Any]) -> None:
    """Print a payload with secrets replaced by '***'."""
    import copy
    clean = copy.deepcopy(payload)
    for server_list_key in ("auth_servers", "acct_servers"):
        for srv in clean.get(server_list_key, []):
            if "secret" in srv:
                srv["secret"] = "***"
    auth = clean.get("auth", {})
    if "psk" in auth:
        auth["psk"] = "***"
    radsec = clean.get("radsec", {})
    for key in ("client_cert", "client_key", "cacerts"):
        if key in radsec:
            radsec[key] = "***"
    print(json.dumps(clean, indent=2))


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = build_parser()
    args   = parser.parse_args()
    sys.exit(run(args))


if __name__ == "__main__":
    main()
