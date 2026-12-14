# YT 音樂下載器 (MP3 / MP4)

一款專為 Windows 設計的深色現代化桌面下載工具，基於 `yt-dlp`、`FFmpeg` 與 `mutagen`，支援下載 YouTube 與 YouTube Music 的高音質 MP3 與高畫質 MP4。

## 主要功能

- **深色獨立桌面視窗**：自動以獨立 App 視窗開啟（無瀏覽器分頁與網址列），貼上網址即自動解析影片縮圖、時長與可用格式，並透過 SSE 即時更新下載進度、速度與預估剩餘時間。
- **完整播放清單（Playlist）批次下載**：支援貼上 YouTube / YouTube Music 大型播放清單連結（一般清單最高 5,000 首，Mix 自動合輯上限 200 首防無限循環；純清單自動載入，帶清單參數的單曲可一鍵切換整個清單），支援曲目篩選、「只選未下載」、自動偵測與跳過已下載檔案、建立清單子資料夾、佇列批次下載與一鍵全部取消。
- **MP3 音訊下載**：支援 `320 / 256 / 192 / 128 kbps` 音質選擇。
- **自動封面與 ID3v2.3 歌曲標籤**：自動將影片縮圖轉為高畫質 JPEG 嵌入封面，並以 Windows 檔案總管、手機與播放器相容度最高的 **ID3v2.3** 格式寫入歌名、歌手、專輯與年份，下載前可直接編輯標籤。
- **MP4 影片下載**：依來源動態解析可用解析度（`最高畫質`、`4K`、`2K`、`1080p`、`720p`、`480p`、`360p`），1080p 以下優先採用相容性最高的 H.264 + AAC 封裝。
- **原生桌面整合**：預設直接儲存至系統「音樂」資料夾（`Music`，亦可用 Windows 原生資料夾選擇視窗隨時變更）、完成後一鍵播放或在檔案總管定位檔案、以及右上角一鍵檢查更新 `yt-dlp` 引擎。

## 環境需求

- Windows 10 / 11（內建 Microsoft Edge 或 Chrome）
- Python 3.10+
- （建議）Node.js（供新版 `yt-dlp` 解析 YouTube JS challenge）

## 安裝與啟動

1. 下載或 clone 本專案：
   ```bash
   git clone https://github.com/hinayoumiya-0721/yt-music-downloader.git
   cd yt-music-downloader
   ```
2. **首次安裝**：雙擊 `setup.bat`，將自動建立 `.venv` 虛擬環境、安裝 `yt-dlp` 與 `mutagen`，並從 `yt-dlp/FFmpeg-Builds` 下載可攜式 `ffmpeg.exe` / `ffprobe.exe` 至 `bin/`。
3. **啟動軟體**：
   - 雙擊 `啟動音樂下載器.vbs` 即可直接開啟獨立桌面視窗（無終端機黑窗）。
   - 雙擊 `建立桌面捷徑.bat` 可在桌面建立「YT 音樂下載器」捷徑。
   - 如需查看除錯紀錄，可執行 `啟動音樂下載器.bat --debug`。

## 專案結構

- `app.py`：本機 HTTP / SSE 伺服器與獨立桌面視窗啟動程式
- `downloader.py`：基於 `yt-dlp`、`FFmpeg` 與 `mutagen` 的下載、轉檔與 ID3v2.3 標籤引擎
- `static/`：現代化深色桌面前端介面（`index.html`、`styles.css`、`app.js`、`icon.svg`）
- `setup.bat` / `setup_env.py`：一鍵初始化虛擬環境與可攜式 FFmpeg 腳本
- `啟動音樂下載器.vbs` / `啟動音樂下載器.bat` / `建立桌面捷徑.bat`：Windows 啟動與捷徑腳本
