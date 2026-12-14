"""CategoryRegistry 测试:从配置段加载分类树,按名/路径查询。

纯逻辑,无文件 I/O:分类只在 data/config.json 维护一份。
"""
from src.processing.categories import CategoryRegistry

RAW = {
    "ai-research": {
        "enabled": True,
        "display_name": "AI 研究",
        "threshold": 7.0,
        "digest_limit": 5,
        "children": ["ai-vendor", "ai-researcher", "ai-papers"],
    },
    "systems": {
        "enabled": True,
        "display_name": "系统工程",
        "threshold": 5.0,
        "digest_limit": 3,
        "children": ["eng-blog", "framework", "cn-tech"],
    },
    "finance": {"enabled": False, "display_name": "财经", "threshold": 6.0, "digest_limit": 3, "children": []},
}


def test_registry_loads_enabled_categories():
    """CategoryRegistry 加载 enabled 分类,过滤 disabled。"""
    reg = CategoryRegistry(RAW)
    names = [c.name for c in reg.all()]
    assert names == ["ai-research", "systems"]  # 配置顺序
    assert "finance" not in names


def test_registry_get_by_name():
    """按分类名获取 CategoryConfig。"""
    cat = CategoryRegistry(RAW).get("ai-research")
    assert cat is not None
    assert cat.threshold == 7.0
    assert cat.digest_limit == 5
    assert cat.display_name == "AI 研究"


def test_registry_get_unknown_returns_none():
    """未知分类返回 None。"""
    assert CategoryRegistry(RAW).get("nonexistent") is None


def test_registry_get_by_path_finds_parent():
    """按路径(如 ai-research/ai-vendor)查询时,匹配父分类 ai-research。"""
    cat = CategoryRegistry(RAW).get_by_path("ai-research/ai-vendor")
    assert cat is not None
    assert cat.name == "ai-research"


def test_registry_get_by_path_exact_match():
    """路径恰好等于分类名时直接匹配。"""
    cat = CategoryRegistry(RAW).get_by_path("ai-research")
    assert cat is not None
    assert cat.name == "ai-research"


def test_registry_get_by_path_no_match():
    """无匹配前缀时返回 None。"""
    assert CategoryRegistry(RAW).get_by_path("unknown/sub") is None
    assert CategoryRegistry(RAW).get_by_path("") is None


def test_registry_category_tree_json():
    """category_tree_json 返回分类树 JSON 字符串,供 prompt 注入。"""
    tree = CategoryRegistry(RAW).category_tree_json()
    assert "ai-research" in tree
    assert "systems" in tree
    assert "ai-vendor" in tree  # children
    assert "finance" not in tree


def test_registry_applies_defaults():
    """缺字段时取默认值:显示名用分类 ID,阈值 5.0,配额 5。"""
    reg = CategoryRegistry({"video": {"enabled": True}})
    cat = reg.get("video")
    assert cat is not None
    assert cat.display_name == "video"
    assert cat.threshold == 5.0
    assert cat.digest_limit == 5
    assert cat.children == []


def test_registry_empty_raw():
    """空配置段时 registry 为空。"""
    reg = CategoryRegistry({})
    assert reg.all() == []
    assert reg.get("anything") is None
