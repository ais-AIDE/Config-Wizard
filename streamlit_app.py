# Streamlit Community Cloud entrypoint shim.
# Streamlit Cloud expects `streamlit_app.py`. The real wizard lives in
# `config_wizard.py` so the native macOS bundle (desktop.py + pywebview) can
# share the exact same module name without confusion.
import runpy

runpy.run_path("config_wizard.py", run_name="__main__")
