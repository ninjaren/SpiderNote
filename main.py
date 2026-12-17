"""視窗程式入口。

執行：python main.py
自我檢查（打包後驗證用）：python main.py --selftest 輸出檔路徑
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def run_selftest(out_path: str) -> int:
    """不開視窗，驗證關鍵零件能在目前環境（含打包後的 exe）正常運作，結果寫入檔案。

    檢查：插件自動載入、視窗可建立、PDF／MD／TXT 匯出可用。
    exe 以視窗模式打包時沒有主控台輸出，所以結果寫檔，並以結束碼表示成敗。
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    lines: list[str] = []
    ok = True
    try:
        from PySide6.QtWidgets import QApplication

        from app.core.registry import extractors, fetchers
        from app.core.settings import SettingsStore
        from app.plugins import load_builtin_plugins, load_errors
        from app.services.export import available_exporters, export_to_file
        from app.ui.main_window import MainWindow
        from app.ui.theme import apply_theme

        app = QApplication([])
        apply_theme(app)
        load_builtin_plugins()
        lines.append(f"fetchers={fetchers.names()} extractors={extractors.names()}")
        lines.append(f"exporters={list(available_exporters())} load_errors={load_errors}")
        assert "requests" in fetchers and "bs4" in extractors, "內建插件未載入"
        assert not load_errors, f"插件載入失敗：{load_errors}"

        with tempfile.TemporaryDirectory() as tmp:
            MainWindow(settings_store=SettingsStore(Path(tmp) / "s.json"))
            for fmt in ("pdf", "md", "txt"):
                saved = export_to_file("# 自我檢查\n\n中文內容", str(Path(tmp) / "t"), fmt)
                size = Path(saved).stat().st_size
                assert size > 0, f"{fmt} 匯出檔是空的"
                lines.append(f"export {fmt}: {size} bytes")
        # 動態網頁瀏覽器：驅動程式有打包就算通過；Chromium 沒裝只記錄為警告（不影響其他功能）
        try:
            from app.core.errors import FetchError
            browser = fetchers.create("playwright")
            try:
                browser._ensure_started()
                lines.append("playwright: 瀏覽器可啟動")
            except FetchError as e:
                lines.append(f"playwright: 不可用（{e}）")
            finally:
                browser.close()
        except Exception as e:
            lines.append(f"playwright: 檢查失敗 {type(e).__name__}: {e}")
        lines.append("SELFTEST OK")
    except Exception as e:  # 任何失敗都要記下來，並以結束碼 1 回報
        ok = False
        lines.append(f"SELFTEST FAILED: {type(e).__name__}: {e}")
    Path(out_path).write_text("\n".join(lines), encoding="utf-8")
    return 0 if ok else 1


def main() -> int:
    # 自我檢查模式：不開視窗，只驗證環境並以結束碼回報（供打包腳本使用）
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        return run_selftest(sys.argv[2])

    # Qt 相關模組放在函式內才匯入：自我檢查與命令列用途不必為此付出載入時間

    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.core.logging_setup import install_excepthooks, log_path
    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    app = QApplication(sys.argv)
    apply_theme(app)

    class ErrorBridge(QObject):
        """把「任何執行緒」發生的錯誤轉到主執行緒顯示。

        Qt 的視窗元件只能在主執行緒操作；背景執行緒若直接彈出對話框可能造成當機。
        透過訊號傳遞時，Qt 會自動排進主執行緒的事件佇列再執行。
        """

        occurred = Signal(str)

    def show_error(message: str) -> None:
        """未預期的錯誤：寫進記錄檔後，用對話框告知使用者，程式不直接消失。"""
        QMessageBox.critical(None, "發生未預期的錯誤",
                             f"{message}\n\n詳細資訊已寫入記錄檔：\n{log_path()}")

    bridge = ErrorBridge()
    bridge.occurred.connect(show_error)
    install_excepthooks(bridge.occurred.emit)
    window = MainWindow()
    window.show()
    return app.exec()  # 進入事件迴圈，直到視窗關閉；回傳值作為程式結束碼


if __name__ == "__main__":
    sys.exit(main())
