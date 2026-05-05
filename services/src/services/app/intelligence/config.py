"""World intelligence V1 deterministic configuration."""

from __future__ import annotations

MAIN_CATEGORIES = (
    "政治",
    "国际",
    "军事",
    "经济",
    "科技",
    "社会",
    "文化",
    "娱乐",
    "体育",
)

TOPIC_TAGS_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    "政治": ("选举", "政权", "政策", "立法", "司法", "监管", "党派", "治理", "抗议"),
    "国际": ("外交", "联盟", "制裁", "谈判", "移民", "国际组织", "边境", "援助", "地缘博弈"),
    "军事": ("冲突", "军演", "部署", "武器", "军工", "停火", "升级", "伤亡", "情报"),
    "经济": ("市场", "货币", "通胀", "利率", "财报", "公司", "并购", "产业", "供应链", "就业"),
    "科技": ("AI", "网络安全", "芯片", "互联网", "平台", "开源", "科研", "航天", "机器人", "生物技术"),
    "社会": ("公共卫生", "灾害", "事故", "教育", "治安", "人口", "劳工", "住房", "城市", "环境"),
    "文化": ("出版", "艺术", "思想", "宗教", "学术", "人文", "价值观", "亚文化"),
    "娱乐": ("明星", "作品", "影视", "音乐", "综艺", "平台舆论", "内容工业", "名人事件"),
    "体育": ("赛事", "球队", "球员", "联盟", "转会", "纪录", "奖牌", "场外风波"),
}

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "政治": (
        "election", "policy", "parliament", "government", "president", "senate", "cabinet", "legislation",
        "选举", "政策", "议会", "政府", "总统", "立法", "司法", "内阁",
    ),
    "国际": (
        "diplomacy", "alliance", "sanction", "summit", "border", "nato", "united nations", "tariff",
        "外交", "联盟", "制裁", "峰会", "边境", "关税", "联合国", "谈判",
    ),
    "军事": (
        "missile", "strike", "military", "army", "navy", "air force", "war", "battle", "drone", "coup",
        "导弹", "打击", "军事", "军队", "海军", "空军", "战争", "冲突", "无人机", "政变",
    ),
    "经济": (
        "market", "inflation", "gdp", "earnings", "funding", "merger", "acquisition", "supply chain", "jobs",
        "市场", "通胀", "利率", "降息", "加息", "债券", "美元", "财报", "融资", "并购", "供应链", "就业",
    ),
    "科技": (
        "ai", "agent", "model", "chip", "cyber", "security", "software", "open source", "robot", "space",
        "人工智能", "智能体", "模型", "芯片", "网络安全", "软件", "开源", "机器人", "航天", "协议",
    ),
    "社会": (
        "earthquake", "flood", "school", "hospital", "crime", "housing", "climate", "wildfire", "outbreak",
        "police", "shooting", "arrest", "shelter", "emergency", "lockdown", "jail", "prison", "court", "judge", "fire", "blaze",
        "地震", "洪水", "学校", "医院", "犯罪", "住房", "气候", "山火", "疫情", "公共卫生",
        "警察", "枪击", "逮捕", "避难所", "紧急", "封锁", "监狱", "法庭", "法官", "火灾", "治安",
    ),
    "文化": ("book", "museum", "religion", "university", "philosophy", "literature", "art", "出版", "博物馆", "宗教", "大学", "文学", "艺术"),
    "娱乐": ("movie", "music", "celebrity", "streaming", "tv", "box office", "album", "电影", "音乐", "明星", "流媒体", "影视", "票房", "专辑"),
    "体育": ("match", "tournament", "league", "team", "player", "olympic", "cup", "championship", "比赛", "赛事", "联赛", "球队", "球员", "奥运", "冠军"),
}

TAG_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AI": ("ai", "artificial intelligence", "model", "agent", "llm", "人工智能", "模型", "智能体", "大模型"),
    "网络安全": ("cyber", "cve", "ransomware", "malware", "exploit", "vulnerability", "breach", "网络安全", "漏洞", "攻击", "勒索软件", "入侵"),
    "芯片": ("chip", "semiconductor", "gpu", "foundry", "芯片", "半导体", "显卡", "晶圆厂"),
    "互联网": ("internet", "web", "browser", "social media", "互联网", "浏览器", "社交媒体"),
    "平台": ("platform", "ecosystem", "app store", "protocol", "平台", "生态", "协议"),
    "开源": ("open source", "github", "apache", "linux", "开源", "github", "linux"),
    "科研": ("research", "paper", "laboratory", "study", "研究", "论文", "实验室"),
    "航天": ("space", "satellite", "rocket", "orbit", "航天", "卫星", "火箭", "轨道"),
    "机器人": ("robot", "humanoid", "automation", "机器人", "人形机器人", "自动化"),
    "生物技术": ("biotech", "gene", "drug", "vaccine", "生物技术", "基因", "药物", "疫苗"),
}

CLASSIFICATION_CONFIDENCE_THRESHOLD = 0.7
SOURCE_HEALTH_THRESHOLD_RATIO = 0.3
SOURCE_HEALTH_MIN_EXPECTED_ITEMS = 24
MODEL_MERGE_DECISION_BUDGET = 30
DEFAULT_SINCE_HOURS = 24
DEFAULT_TOP_EVENT_LIMIT = 10
DEFAULT_CATEGORY_EVENT_LIMIT = 8
DEFAULT_PRIORITY_QUEUE_LIMIT = 24
DEFAULT_READ_ARCHIVE_LIMIT = 48
DEFAULT_FOLLOWUP_QUEUE_LIMIT = 16
# 「持续关注」入栏阈值：来源数 ≥ 7 或 时间线增量 ≥ 3
FOLLOWUP_SOURCE_COUNT_THRESHOLD = 7
FOLLOWUP_TIMELINE_UPDATES_THRESHOLD = 3
DEFAULT_MICRO_BATCH_MINUTES = 5
DEFAULT_MODEL_INFERENCE_EVENT_BUDGET = 64
DEFAULT_UNLIMITED_BUDGET_STORY_LIMIT = 128
DEFAULT_BACKLOG_PENDING_RAW_THRESHOLD = 120
DEFAULT_BACKLOG_STORY_LIMIT = 48
DEFAULT_REMOTE_CLOUD_BATCH_SIZE = 8
DEFAULT_REMOTE_IMPORTANCE_CLOUD_BATCH_SIZE = 4
DEFAULT_REMOTE_MODEL_INFERENCE_EVENT_BUDGET = 8
DEFAULT_REMOTE_STORY_LIMIT = 48
DEFAULT_REMOTE_BACKLOG_STORY_LIMIT = 32
DEFAULT_STALE_CLAIM_MINUTES = 30
DEFAULT_MAX_PROCESS_ATTEMPTS = 3
DEFAULT_RETRY_AFTER_SECONDS = 300
DEFAULT_TIMEOUT_RETRY_AFTER_SECONDS = 900
DEFAULT_RATE_LIMIT_RETRY_AFTER_SECONDS = 1800
DEFAULT_MERGE_TIMEOUT_RETRY_AFTER_SECONDS = 1200
DEFAULT_CLASSIFICATION_TIMEOUT_RETRY_AFTER_SECONDS = 900
DEFAULT_IMPORTANCE_TIMEOUT_RETRY_AFTER_SECONDS = 900
DEFAULT_LOCALIZATION_TIMEOUT_RETRY_AFTER_SECONDS = 1200
DEFAULT_MERGE_LLM_CANDIDATE_LIMIT = 3
DEFAULT_CONTEXT_BUDGET = 8
DEFAULT_RAW_ITEM_RETENTION_DAYS = 2
DEFAULT_INACTIVE_EVENT_RETENTION_DAYS = 30
READ_STATE_UNREAD = "unread"
READ_STATE_READ = "read"
ATTENTION_STATE_FRESH = "fresh"
ATTENTION_STATE_UPDATED = "updated"
ATTENTION_STATE_SETTLED = "settled"
FRONTDOOR_STATE_UNREAD = "未读"
FRONTDOOR_STATE_INCREMENTAL = "增量"
FRONTDOOR_STATE_READ = "已读"
ROUGH_AUTHORITY_PUBLISHERS = {
    # Western wire services
    "Reuters",
    "Associated Press",
    "BBC",
    "New York Times",
    # Chinese authoritative sources (cn_wire / cn_hotlist publishers)
    "中国新闻网",
    "联合早报",
    "财新网",
    "澎湃新闻",
    "人民网",
    "新华网",
    "36Kr",
    "IT之家",
    "新浪新闻",
    "腾讯新闻",
}
OFFICIAL_SOURCE_HINTS = ("gov", "mil", "who.int", "un.org", "europa.eu")
IMPORTANCE_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1}
CONTINUITY_ORDER = {"turning": 3, "new": 2, "continuing": 1}
WORLD_INTELLIGENCE_BUNDLE_CONTRACT_NAME = "world_intelligence_bundle_v1"
WORLD_INTELLIGENCE_BUNDLE_PAYLOAD_MODE = "world_intelligence_bundle"
WORLD_INTELLIGENCE_HEADLINE = "过去24小时世界态势图"
