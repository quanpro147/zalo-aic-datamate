import marimo

__generated_with = "0.17.0"
app = marimo.App(width="medium")

@app.cell
def _():
    import marimo as mo
    import subprocess, sys
    from pathlib import Path
    return Path, mo, subprocess, sys

@app.cell
def _(mo):
    mo.md("""# Round 4 portable resume — molab RTX Pro 6000 Blackwell 96 GB

Drive is scoped to the verified ZAIC folder ID, avoiding the duplicate ZAIC
folder and shortcut. Cached OAuth is reused; if needed, open the authorization
URL and paste the code into the prompt.
""")
    return

@app.cell
def _():
    from gdrive_fsspec import GoogleDriveFileSystem
    import base64 as _base64
    import json as _json
    from pathlib import Path as _Path
    from dotenv import dotenv_values as _dotenv_values, set_key as _set_key
    from google.oauth2.credentials import Credentials as _Credentials
    from pydata_google_auth.cache import READ_WRITE as _default_cache

    class _DriveCredentialsCache:
        # MoLab persists .env privately; the default HOME cache is scratch storage.
        _path = _Path.cwd() / ".env"
        _key = "ZAIC_GDRIVE_OAUTH_B64"

        def load(self):
            value = _dotenv_values(self._path).get(self._key)
            if value:
                return _Credentials.from_authorized_user_info(
                    _json.loads(_base64.b64decode(value).decode("utf-8")))
            return _default_cache.load()

        def save(self, credentials):
            encoded = _base64.b64encode(credentials.to_json().encode("utf-8")).decode("ascii")
            _set_key(str(self._path), self._key, encoded)
            self._path.chmod(0o600)

    print("Connecting Drive; complete the authorization prompt if shown.", flush=True)
    fs = GoogleDriveFileSystem(
        root_file_id="1ApQAnJ772i6ZcjD2LG-uXO82OotaiYKO",
        token="cache",
        auth_kwargs={"use_local_webserver": False,
                     "credentials_cache": _DriveCredentialsCache()},
        use_listings_cache=False,
        skip_instance_cache=True,
    )
    return (fs,)

@app.cell
def _(mo):
    drive_root=mo.ui.text(value=".",label="Drive root (ZAIC folder already selected)")
    source_run=mo.ui.text(value="lora_v2_a100_20261114_071730_113063",label="Colab run name")
    source_checkpoint=mo.ui.text(value="checkpoint-0040",label="Last complete checkpoint")
    molab_run=mo.ui.text(value="round4_molab_probe_20261114_0040_to_0050",label="New molab run name")
    stop_after=mo.ui.number(value=50,start=1,step=10,label="Stop after optimizer step")
    run=mo.ui.run_button(label="Run portable resume probe")
    mo.vstack([drive_root,source_run,source_checkpoint,molab_run,stop_after,run])
    return drive_root, molab_run, run, source_checkpoint, source_run, stop_after

@app.cell
def _(fs, source_checkpoint, source_run):
    resume_preflight = {
        "dataset_manifest": fs.exists("khoa/lora_v2_train/DATA_MANIFEST.json"),
        "source_checkpoint": fs.exists("khoa/results/" + source_run.value + "/" + source_checkpoint.value + "/checkpoint_state.json"),
        "parent_adapter": fs.exists("khoa/results/lora_v2_a100_20261112_144332_752036/checkpoint-0021/adapter_config.json"),
    }
    print("Drive preflight:", resume_preflight, flush=True)
    assert all(resume_preflight.values()), "Missing training assets in selected ZAIC folder"
    return (resume_preflight,)

@app.cell
def _(Path, drive_root, fs, mo, molab_run, resume_preflight, run, source_checkpoint, source_run, stop_after):
    if run.value:
        assert all(resume_preflight.values()), "Drive preflight failed"
        print("Resume probe requested: checking Drive and preparing files...", flush=True)
        here=Path(__file__).resolve().parent
        from run_molab_resume import main as run_resume
        arguments=["--drive_root",drive_root.value,"--source_run",source_run.value,
                   "--source_checkpoint",source_checkpoint.value,"--molab_run",molab_run.value,
                   "--stop_after_step",str(int(stop_after.value))]
        run_resume(arguments,fs=fs)
        mo.md(f"Completed and synced to `ZAIC/khoa/results/{molab_run.value}`")
    return

if __name__ == "__main__":
    app.run()
