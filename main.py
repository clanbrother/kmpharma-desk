"""KM Pharma Desk – start here."""
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from pharmadesk import APP_NAME, db
from pharmadesk.ui.common import apply_theme
from pharmadesk.ui.main_window import LoginDialog, MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    apply_theme(app)
    try:
        conn = db.connect()
    except Exception as e:
        QMessageBox.critical(None, APP_NAME, f"The data file could not be opened:\n{e}\n\nRestore a backup from the backups folder.")
        return 1
    if LoginDialog(conn).exec() != LoginDialog.Accepted:
        return 0
    win = MainWindow(conn)
    win.show()
    win.go(0)
    win.check_updates_later()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
