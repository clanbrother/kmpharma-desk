"""Update prompts shared by the main window and Settings."""
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from .. import APP_VERSION, updater
from .common import ask, info, warn


def run_update(window, found: dict):
    """Ask, download, hand over to the helper script and close the app."""
    notes = f"\n\nWhat's new:\n{found['notes'][:600]}" if found.get("notes") else ""
    if not ask(window, f"Version {found['version']} is available (you have {APP_VERSION}).{notes}\n\n"
                       "Your data is not touched. The program will close and open again by itself.",
               "Update available", "Update now", "Later"):
        return
    if not updater.can_self_update():
        info(window, "Automatic update works in the installed Windows program. Download the new version from the page that opens next.")
        webbrowser.open(f"https://github.com/{updater.REPO}/releases/latest")
        return
    dlg = QProgressDialog("Downloading update…", None, 0, 100, window)
    dlg.setWindowModality(Qt.WindowModal); dlg.setMinimumDuration(0); dlg.setValue(0)

    def prog(done, total):
        dlg.setValue(int(done * 100 / total) if total else 0); QApplication.processEvents()
    try:
        new_dir = updater.download(found["url"], prog)
        dlg.close()
        window.close()          # makes the exit backup
        updater.apply_and_restart(new_dir)
        QApplication.quit()
    except Exception as e:
        dlg.close()
        warn(window, f"The update could not be installed. Your program is unchanged.\n\n{e}")


def check_now(window):
    found, err = updater.check_latest_detail()
    if found:
        run_update(window, found)
    elif err:
        if ask(window, f"Could not check for updates (you have v{APP_VERSION}).\n\nReason: {err[:300]}\n\nOpen the download page in your browser instead?",
               "Update check", "Open page", "Close"):
            webbrowser.open(f"https://github.com/{updater.REPO}/releases/latest")
    else:
        info(window, f"You are on the latest version (v{APP_VERSION}).")
