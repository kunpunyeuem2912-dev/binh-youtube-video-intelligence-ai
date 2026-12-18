# video_engine/

Xử lý video/audio bằng FFmpeg và phân tích văn bản phụ đề.

## Trạng thái

**Phase 0: chưa có mã nguồn.** Triển khai ở Phase 2 (`TASK_TRACKER.md` T2-06, T2-07).

## Thành phần dự kiến

```
video_engine/
├── url_parser.py      # allowlist host/path YouTube → video_id (chống SSRF)
├── transcript.py      # parse SRT/VTT/plain → segments
├── ffmpeg.py          # wrapper ffmpeg/ffprobe, chỉ media người dùng sở hữu
├── audio_features.py  # loudness (ebur128), khoảng lặng
└── scene.py           # phát hiện chuyển cảnh
```

## Giới hạn pháp lý và kỹ thuật

- **Không** tải stream/video từ YouTube. FFmpeg chỉ chạy trên file người dùng upload hoặc sở hữu.
- Transcript công khai chỉ nhận qua upload của người dùng; không scrape.
- Giới hạn `VIDEO_ENGINE_MAX_SECONDS`, chạy CPU, timeout cứng mỗi job.

## Phụ thuộc môi trường

`ffmpeg` và `ffprobe` **chưa được cài** trong container phát triển hiện tại. Phase 2 phải thêm vào Dockerfile (`apt-get install ffmpeg`) và kiểm tra bằng `GET /health/ready`.
