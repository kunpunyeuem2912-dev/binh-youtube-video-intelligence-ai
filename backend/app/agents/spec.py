"""Đặc tả 10 agent chuyên môn.

`order` là thứ tự mặc định; `depends_on` quyết định agent nào bị bỏ qua khi phụ thuộc lỗi.
`requires` liệt kê dữ liệu cần có; thiếu thì agent vẫn chạy nhưng phải khai `data_gaps`.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AgentSpec:
    key: str
    name_vi: str
    role_vi: str
    order: int
    mission: str
    checklist: tuple[str, ...]
    requires: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    mock_claims: tuple[str, ...] = ()
    mock_actions: tuple[str, ...] = ()
    tags: tuple[str, ...] = field(default_factory=tuple)


AGENTS: tuple[AgentSpec, ...] = (
    AgentSpec(
        key="video_intelligence",
        name_vi="Video Intelligence",
        role_vi="Bóc tách video thành dữ kiện kiểm chứng được",
        order=1,
        mission=(
            "Chuyển metadata công khai của video thành bộ dữ kiện: chủ đề, định dạng, độ dài, "
            "tín hiệu tương tác, cấu trúc nội dung suy ra từ tiêu đề/mô tả/tag."
        ),
        checklist=(
            "Xác định chủ đề và nhóm nội dung (giáo dục, giải trí, tin tức, review...)",
            "Đọc độ dài, số lượt xem, lượt thích, bình luận từ metadata công khai",
            "Suy ra tỉ lệ tương tác và nhận xét mức hấp dẫn tương đối",
            "Chỉ ra dữ kiện nào còn thiếu để kết luận sâu hơn",
        ),
        requires=("video_metadata", "derived_metrics"),
        mock_claims=(
            "Video thuộc nhóm nội dung {topic} với độ dài {duration} giây, phù hợp định dạng {fmt}.",
            "Tỉ lệ tương tác ước tính {engagement} trên số lượt xem công khai, ở mức {engagement_level}.",
        ),
        mock_actions=(
            "Chuẩn hoá phần mô tả và tag theo đúng chủ đề {topic} để tăng khả năng được gợi ý.",
            "Giữ độ dài quanh {duration} giây cho các video cùng định dạng để so sánh công bằng.",
        ),
        tags=("discovery",),
    ),
    AgentSpec(
        key="hook_analyst",
        name_vi="Hook Analyst",
        role_vi="Phân tích 15 giây mở đầu",
        order=2,
        mission=(
            "Đánh giá hook dựa trên tiêu đề, mô tả và cấu trúc mở đầu suy ra được; "
            "nêu rõ giới hạn vì không có transcript."
        ),
        checklist=(
            "Đọc tiêu đề và 2 câu đầu của mô tả để tìm lời hứa chính",
            "Đánh giá mức cụ thể của lời hứa (con số, thời gian, kết quả)",
            "Đề xuất 3 biến thể hook ngắn hơn, cụ thể hơn",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        limitations=("Không có transcript/khung hình nên không đo được hook thực tế trong 15 giây đầu.",),
        mock_claims=(
            "Lời hứa chính trong tiêu đề là: {title_hook}. Mức cụ thể {specificity}.",
            "Tiêu đề dài {title_len} ký tự, {title_verdict}.",
        ),
        mock_actions=(
            "Viết lại 3 giây đầu bằng một con số cụ thể thay vì mô tả chung.",
            "Đưa kết quả chính lên trước 5 giây và bỏ phần giới thiệu dài.",
        ),
        tags=("content",),
    ),
    AgentSpec(
        key="retention_analyst",
        name_vi="Retention Analyst",
        role_vi="Chẩn đoán giữ chân người xem",
        order=3,
        mission=(
            "Đưa ra giả thuyết về điểm rơi giữ chân dựa trên độ dài, nhịp nội dung suy ra từ metadata; "
            "tuyệt đối không bịa đường cong retention."
        ),
        checklist=(
            "So sánh độ dài video với định dạng nội dung",
            "Chỉ ra các mốc thường rơi người xem theo cấu trúc suy luận",
            "Đề xuất thay đổi nhịp và điểm chèn CTA",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        limitations=(
            "Retention thật cần YouTube Analytics của chủ kênh (OAuth) — chưa có trong chế độ công khai.",
            "Mọi nhận định giữ chân ở đây là giả thuyết cần kiểm chứng bằng dữ liệu kênh.",
        ),
        mock_claims=(
            "Với độ dài {duration} giây, rủi ro rơi người xem cao nhất thường ở mốc {drop_point} giây.",
            "Tỉ lệ tương tác {engagement} cho thấy mức giữ chân tương đối {retention_hint}.",
        ),
        mock_actions=(
            "Chèn điểm nhấn mới ở mốc {drop_point} giây để giữ nhịp.",
            "Rút ngắn phần dẫn nhập còn tối đa 15 giây.",
        ),
        tags=("diagnosis",),
    ),
    AgentSpec(
        key="viral_title",
        name_vi="Viral Title Agent",
        role_vi="Tối ưu tiêu đề",
        order=4,
        mission="Đề xuất tiêu đề theo công thức đã kiểm chứng, giữ trung thực với nội dung.",
        checklist=(
            "Chấm tiêu đề hiện tại theo độ cụ thể, cảm xúc, từ khoá",
            "Đề xuất 5 tiêu đề mới dưới 60 ký tự",
            "Cảnh báo tiêu đề gây hiểu sai (clickbait lệch nội dung)",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        mock_claims=(
            "Tiêu đề hiện tại dài {title_len} ký tự, {title_verdict}.",
            "Tiêu đề chứa {keyword_count} từ khoá chính, mức phủ từ khoá {keyword_level}.",
        ),
        mock_actions=(
            "A/B test 3 tiêu đề dưới 60 ký tự, giữ nguyên phần hứa hẹn cốt lõi.",
            "Đưa con số cụ thể vào đầu tiêu đề để tăng độ tin.",
        ),
        tags=("discovery",),
    ),
    AgentSpec(
        key="seo_specialist",
        name_vi="SEO Specialist",
        role_vi="Tối ưu tìm kiếm và metadata",
        order=5,
        mission="Tối ưu mô tả, tag, chương và từ khoá dựa trên metadata công khai.",
        checklist=(
            "Kiểm tra độ dài mô tả và số tag hiện có",
            "Đề xuất cấu trúc mô tả 3 đoạn + chương",
            "Đề xuất bộ tag theo chủ đề và biến thể tìm kiếm",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        mock_claims=(
            "Mô tả hiện tại dài {desc_len} ký tự, số tag {tag_count}, {seo_verdict}.",
            "Từ khoá chính xuất hiện {keyword_count} lần trong tiêu đề và tag.",
        ),
        mock_actions=(
            "Viết lại mô tả 3 đoạn, đoạn đầu chứa từ khoá chính trong 150 ký tự đầu.",
            "Thêm 5-8 tag biến thể tìm kiếm, tránh tag rác.",
        ),
        tags=("discovery",),
    ),
    AgentSpec(
        key="thumbnail_expert",
        name_vi="Thumbnail Expert",
        role_vi="Đánh giá và đề xuất thumbnail",
        order=6,
        mission="Đánh giá thumbnail từ URL công khai ở mức cấu trúc; không suy đoán CTR.",
        checklist=(
            "Kiểm tra có thumbnail tuỳ chỉnh hay không",
            "Đề xuất bố cục, số chữ tối đa, độ tương phản",
            "Nêu rõ không đo được CTR nếu chưa có dữ liệu kênh",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        limitations=(
            "Không đọc được nội dung ảnh (vision tắt) nên chỉ đánh giá cấu trúc và sự tồn tại của thumbnail.",
            "CTR thật chỉ có từ YouTube Analytics của chủ kênh.",
        ),
        mock_claims=(
            "Video có thumbnail tuỳ chỉnh: {has_thumb}. Độ phân giải tham chiếu {thumb_res}.",
            "Tiêu đề dài {title_len} ký tự nên thumbnail chỉ nên chứa tối đa 4 từ.",
        ),
        mock_actions=(
            "Thiết kế thumbnail 1280x720, tối đa 4 từ, tương phản cao.",
            "Đặt khuôn mặt/chủ thể ở 1/3 trái, tránh trùng màu nền với giao diện YouTube.",
        ),
        tags=("discovery",),
    ),
    AgentSpec(
        key="cta_engagement",
        name_vi="CTA & Engagement Agent",
        role_vi="Thiết kế lời kêu gọi và tương tác",
        order=7,
        mission="Đề xuất CTA và chuỗi tương tác phù hợp, không spam.",
        checklist=(
            "Xác định CTA phù hợp mục tiêu (sub, comment, playlist)",
            "Đề xuất vị trí CTA theo độ dài video",
            "Đề xuất câu hỏi ghim bình luận",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        mock_claims=(
            "Số bình luận công khai {comments} trên {views} lượt xem, mức thảo luận {comment_level}.",
            "Độ dài {duration} giây cho phép đặt 2 CTA mà không phá nhịp.",
        ),
        mock_actions=(
            "Chèn CTA mềm ở giây thứ {cta_point} và CTA cuối video.",
            "Ghim một câu hỏi mở để kéo bình luận trong 24 giờ đầu.",
        ),
        tags=("growth",),
    ),
    AgentSpec(
        key="analytics_detective",
        name_vi="Analytics Detective",
        role_vi="Truy tìm nguyên nhân từ số liệu",
        order=8,
        mission="Đối chiếu số liệu công khai với giả thuyết, nêu rõ dữ liệu nào còn thiếu.",
        checklist=(
            "So sánh lượt xem, lượt thích, bình luận để tìm bất thường",
            "Nêu giả thuyết nguyên nhân và cách kiểm chứng",
            "Liệt kê dữ liệu cần lấy thêm từ YouTube Analytics",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence", "retention_analyst"),
        limitations=(
            "Không có impressions, CTR, watch time, doanh thu — các chỉ số này cần OAuth chủ kênh.",
        ),
        mock_claims=(
            "Tỉ lệ thích/xem là {like_ratio}, {like_verdict} so với mặt bằng chung.",
            "Tỉ lệ bình luận/xem là {comment_ratio}, {comment_verdict}.",
        ),
        mock_actions=(
            "Lấy impressions và CTR từ YouTube Analytics để kiểm chứng giả thuyết tiêu đề.",
            "So sánh watch time của video này với 5 video gần nhất cùng chủ đề.",
        ),
        tags=("diagnosis",),
    ),
    AgentSpec(
        key="competitor_intelligence",
        name_vi="Competitor Intelligence",
        role_vi="So sánh với đối thủ công khai",
        order=9,
        mission=("So sánh video với dữ liệu công khai của kênh khác; không suy đoán dữ liệu nội bộ của họ."),
        checklist=(
            "Xác định kênh cùng chủ đề nếu có dữ liệu",
            "So sánh định dạng, độ dài, tần suất",
            "Nêu rõ giới hạn khi chưa có danh sách đối thủ",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=("video_intelligence",),
        limitations=(
            "Chế độ đối thủ cần danh sách kênh đối thủ; hiện chỉ so sánh ở mức định dạng nội dung.",
        ),
        mock_claims=(
            "Định dạng {fmt} với độ dài {duration} giây thuộc nhóm phổ biến của chủ đề {topic}.",
            "Mức tương tác {engagement} là mốc tham chiếu để so với đối thủ cùng chủ đề.",
        ),
        mock_actions=(
            "Chọn 3 kênh đối thủ cùng chủ đề và ghi lại định dạng, độ dài, tần suất đăng.",
            "So sánh 10 video gần nhất của mỗi kênh theo tỉ lệ tương tác công khai.",
        ),
        tags=("research",),
    ),
    AgentSpec(
        key="content_strategist",
        name_vi="Content Strategist",
        role_vi="Tổng hợp thành kế hoạch nội dung",
        order=10,
        mission="Gộp kết quả các agent thành kế hoạch 4 tuần, ưu tiên theo tác động và công sức.",
        checklist=(
            "Gộp khuyến nghị trùng lặp",
            "Xếp ưu tiên theo tác động/công sức",
            "Đề xuất lịch 4 tuần và chỉ số theo dõi",
        ),
        requires=("video_metadata", "derived_metrics"),
        depends_on=(
            "hook_analyst",
            "retention_analyst",
            "viral_title",
            "seo_specialist",
            "thumbnail_expert",
            "cta_engagement",
            "competitor_intelligence",
        ),
        mock_claims=(
            "Ba nhóm việc tác động cao nhất: tiêu đề, 15 giây đầu, thumbnail.",
            "Chủ đề {topic} phù hợp nhịp đăng 1 video/tuần trong 4 tuần tới.",
        ),
        mock_actions=(
            "Tuần 1: sửa tiêu đề + thumbnail; tuần 2: viết lại hook; tuần 3: SEO mô tả; tuần 4: đo lại.",
            "Theo dõi 4 chỉ số: CTR, retention 30 giây, watch time, bình luận/video.",
        ),
        tags=("planning",),
    ),
)

AGENTS_BY_KEY: dict[str, AgentSpec] = {spec.key: spec for spec in AGENTS}


def ordered_agents() -> list[AgentSpec]:
    return sorted(AGENTS, key=lambda spec: spec.order)
