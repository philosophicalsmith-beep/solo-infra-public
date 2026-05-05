from services.app.openai_compat import build_openai_chat_kwargs, normalize_optional_bool


def test_build_openai_chat_kwargs_disables_thinking_for_siliconflow():
    kwargs = build_openai_chat_kwargs(
        base_url="https://api.siliconflow.cn/v1",
        model="Qwen/Qwen3.5-27B",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0,
        enable_thinking=False,
    )

    assert kwargs["extra_body"] == {"enable_thinking": False}


def test_build_openai_chat_kwargs_skips_extra_body_without_explicit_toggle():
    kwargs = build_openai_chat_kwargs(
        base_url="https://api.siliconflow.cn/v1",
        model="Qwen/Qwen3.5-27B",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0,
        enable_thinking=None,
    )

    assert "extra_body" not in kwargs


def test_normalize_optional_bool_accepts_common_env_values():
    assert normalize_optional_bool("false") is False
    assert normalize_optional_bool("TRUE") is True
    assert normalize_optional_bool("") is None
