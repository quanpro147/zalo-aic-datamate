"""Detached molab training launcher: same Drive folder/credentials as the notebook, then run_molab_resume."""
import base64, json, sys
sys.path.insert(0, "/marimo/molab_round4_resume_v1")
from dotenv import dotenv_values, set_key
from google.oauth2.credentials import Credentials
from gdrive_fsspec import GoogleDriveFileSystem

class Cache:
    path, key = "/marimo/.env", "ZAIC_GDRIVE_OAUTH_B64"
    def load(self):
        return Credentials.from_authorized_user_info(json.loads(base64.b64decode(dotenv_values(self.path)[self.key]).decode()))
    def save(self, credentials):
        set_key(self.path, self.key, base64.b64encode(credentials.to_json().encode()).decode())

fs = GoogleDriveFileSystem(root_file_id="1ApQAnJ772i6ZcjD2LG-uXO82OotaiYKO", token="cache",
                           auth_kwargs={"use_local_webserver": False, "credentials_cache": Cache()},
                           use_listings_cache=False, skip_instance_cache=True)
from monitor_resources import resource_monitor
import run_molab_resume as driver
args = sys.argv[1:]
run = args[args.index("--molab_run") + 1]
with resource_monitor(fs, "khoa/results/" + run):
    driver.main(args, fs=fs)
print("BACKGROUND_RUN_DONE", flush=True)
