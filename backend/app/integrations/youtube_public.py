"""YouTube Data API v3 cho dữ liệu công khai + metadata mock tất định.

Chỉ đọc dữ liệu công khai qua API chính thức. Không tải video, không scraping.
Không có `YOUTUBE_API_KEY` thì chế độ live trả lỗi cấu hình, không tự hạ cấp sang mock.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

import httpx

YOUTUBE_API = "https://www.googleapis.com/youtube/v3/videos"
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
URL_PATTERNS = (
    re.compile(r"(?:youtube\.com/watch\?(?:.*&)?v=)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtu\.be/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/shorts/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/embed/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/live/)([A-Za-z0-9_-]{11})"),
)


class YouTubeError(RuntimeError):
    def __init__(self, message: str, *, code: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class YouTubeNotConfigured(YouTubeError):
    def __init__(self) -> None:
        super().__init__(
            "Thiếu YOUTUBE_API_KEY nên không đọc được dữ liệu công khai", code="YOUTUBE_NOT_CONFIGURED"
        )


def parse_video_id(value: str) -> str:
    raw = (value or "").strip()
    if VIDEO_ID_RE.match(raw):
        return raw
    for pattern in URL_PATTERNS:
        match = pattern.search(raw)
        if match:
            return match.group(1)
    raise ValueError("Không nhận diện được ID video YouTube")


def parse_iso_duration(value: str) -> int:
    match = re.match(
        r"^P(?:(?P<days>\d+)D)?T?(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?$",
        value or "",
    )
    if not match:
        return 0
    parts = {key: int(val or 0) for key, val in match.groupdict().items()}
    return parts["days"] * 86400 + parts["hours"] * 3600 + parts["minutes"] * 60 + parts["seconds"]


def _normalize(item: dict[str, Any]) -> dict[str, Any]:
    snippet = item.get("snippet") or {}
    stats = item.get("statistics") or {}
    details = item.get("contentDetails") or {}
    thumbs = snippet.get("thumbnails") or {}
    best_thumb = (
        thumbs.get("maxres") or thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}
    )
    return {
        "id": item.get("id"),
        "title": snippet.get("title") or "",
        "description": (snippet.get("description") or "")[:5000],
        "channel_id": snippet.get("channelId"),
        "channel_title": snippet.get("channelTitle"),
        "published_at": snippet.get("publishedAt"),
        "tags": list(snippet.get("tags") or [])[:30],
        "category_id": snippet.get("categoryId"),
        "default_audio_language": snippet.get("defaultAudioLanguage"),
        "duration_seconds": parse_iso_duration(details.get("duration", "")),
        "definition": details.get("definition"),
        "caption": details.get("caption"),
        "views": int(stats.get("viewCount") or 0),
        "likes": int(stats.get("likeCount") or 0),
        "comments": int(stats.get("commentCount") or 0),
        "thumbnail_url": best_thumb.get("url"),
        "thumbnail_width": best_thumb.get("width"),
        "thumbnail_height": best_thumb.get("height"),
        "source": "youtube_data_api",
    }


async def fetch_video_metadata(
    video_id: str,
    api_key: str,
    *,
    timeout_seconds: float = 15.0,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    if not api_key.strip():
        raise YouTubeNotConfigured()
    params = {"part": "snippet,statistics,contentDetails", "id": video_id}
    headers = {"x-goog-api-key": api_key.strip()}
    try:
        if client is not None:
            response = await client.get(YOUTUBE_API, params=params, headers=headers, timeout=timeout_seconds)
        else:
            async with httpx.AsyncClient(timeout=timeout_seconds) as owned:
                response = await owned.get(YOUTUBE_API, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise YouTubeError(
            f"Lỗi mạng tới YouTube API: {type(exc).__name__}", code="YOUTUBE_NETWORK", retryable=True
        ) from exc
    if response.status_code == 403:
        raise YouTubeError("YouTube API từ chối (hết quota hoặc khoá không hợp lệ)", code="YOUTUBE_FORBIDDEN")
    if response.status_code == 429:
        raise YouTubeError("YouTube API giới hạn tần suất", code="YOUTUBE_RATE_LIMITED", retryable=True)
    if response.status_code >= 400:
        raise YouTubeError(f"YouTube API trả {response.status_code}", code="YOUTUBE_ERROR")
    try:
        data = response.json()
    except ValueError as exc:
        raise YouTubeError("YouTube API trả body không phải JSON", code="YOUTUBE_BAD_RESPONSE") from exc
    items = data.get("items") or []
    if not items:
        raise YouTubeError("Không tìm thấy video công khai với ID này", code="YOUTUBE_VIDEO_NOT_FOUND")
    return _normalize(items[0])


def mock_video_metadata(video_id: str) -> dict[str, Any]:
    """Metadata mô phỏng tất định — luôn được đánh dấu `source=mock`."""
    seed = int.from_bytes(hashlib.sha256(video_id.encode("utf-8")).digest()[:4], "big")
    topics = ["giáo dục", "công nghệ", "kinh doanh", "đời sống", "giải trí", "du lịch"]
    topic = topics[seed % len(topics)]
    duration = 120 + (seed % 900)
    views = 5000 + (seed % 45000)
    return {
        "id": video_id,
        "title": f"[MOCK] Video {topic} mẫu cho phân tích",
        "description": f"[MOCK] Mô tả mô phỏng về {topic}. Không phải dữ liệu YouTube thật.",
        "channel_id": f"UC{seed:022d}"[:24],
        "channel_title": f"[MOCK] Kênh {topic}",
        "published_at": "2026-01-01T00:00:00Z",
        "tags": [topic, "mock", "video"],
        "category_id": "22",
        "default_audio_language": "vi",
        "duration_seconds": duration,
        "definition": "hd",
        "caption": "false",
        "views": views,
        "likes": int(views * (0.02 + (seed % 30) / 1000)),
        "comments": int(views * (0.001 + (seed % 10) / 10000)),
        "thumbnail_url": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
        "thumbnail_width": 480,
        "thumbnail_height": 360,
        "source": "mock",
    }


def derive_facts(video: dict[str, Any]) -> dict[str, Any]:
    """Số liệu suy ra từ metadata công khai — không phải chỉ số nội bộ của YouTube."""
    duration = int(video.get("duration_seconds") or 0)
    views = max(int(video.get("views") or 0), 1)
    likes = int(video.get("likes") or 0)
    comments = int(video.get("comments") or 0)
    title = video.get("title") or ""
    description = video.get("description") or ""
    tags = video.get("tags") or []
    engagement = (likes + comments) / views
    like_ratio = likes / views
    comment_ratio = comments / views
    fmt = "short" if duration and duration <= 60 else "trung bình" if duration <= 600 else "dài"
    return {
        "topic": (tags[0] if tags else (title.split()[0] if title else "chưa rõ")),
        "duration": duration,
        "fmt": fmt,
        "views": views,
        "likes": likes,
        "comments": comments,
        "engagement": f"{engagement * 100:.2f}%",
        "engagement_level": "cao" if engagement >= 0.05 else "trung bình" if engagement >= 0.02 else "thấp",
        "like_ratio": f"{like_ratio * 100:.2f}%",
        "comment_ratio": f"{comment_ratio * 100:.3f}%",
        "like_verdict": "nổi bật" if like_ratio >= 0.04 else "bình thường" if like_ratio >= 0.015 else "thấp",
        "comment_verdict": "sôi nổi"
        if comment_ratio >= 0.003
        else "bình thường"
        if comment_ratio >= 0.001
        else "mỏng",
        "comment_level": "cao"
        if comment_ratio >= 0.003
        else "trung bình"
        if comment_ratio >= 0.001
        else "thấp",
        "retention_hint": "ổn định" if engagement >= 0.04 else "cần cải thiện",
        "title": title,
        "title_len": len(title),
        "title_hook": (title[:80] or "chưa có tiêu đề"),
        "title_verdict": "nằm trong giới hạn hiển thị" if len(title) <= 60 else "dài hơn 60 ký tự, dễ bị cắt",
        "specificity": "cao" if any(char.isdigit() for char in title) else "thấp",
        "keyword_count": len([tag for tag in tags if tag]) or 0,
        "keyword_level": "khá" if len(tags) >= 5 else "mỏng",
        "desc_len": len(description),
        "seo_verdict": "mô tả đủ dài" if len(description) >= 300 else "mô tả quá ngắn",
        "tag_count": len(tags),
        "has_thumb": "có" if video.get("thumbnail_url") else "không",
        "thumb_res": f"{video.get('thumbnail_width') or 0}x{video.get('thumbnail_height') or 0}",
        "drop_point": max(15, int(duration * 0.18)) if duration else 30,
        "cta_point": max(30, int(duration * 0.65)) if duration else 60,
    }
