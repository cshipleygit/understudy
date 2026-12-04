import pytest

from understudy.settings import SettingsError, check_pdi_url, parse_env, require

PDI = "dev000001.service-now.com"


def test_parse_env_handles_quotes_comments_and_export() -> None:
    env = parse_env(
        "# comment\nexport A=1\nB=\"pa#ss word\"\nC='x=y'\nD=plain # trailing comment\nE=\n"
    )
    assert env == {"A": "1", "B": "pa#ss word", "C": "x=y", "D": "plain", "E": ""}


def test_parse_env_rejects_malformed_lines_without_echoing_values() -> None:
    with pytest.raises(SettingsError) as exc:
        parse_env("not a setting line")
    assert "not a setting line" not in str(exc.value)


def test_parse_env_rejects_unterminated_quote() -> None:
    with pytest.raises(SettingsError, match="unterminated"):
        parse_env('K="secret')


def test_require_names_missing_variables() -> None:
    with pytest.raises(SettingsError, match="SN_PASSWORD"):
        require({"SN_USERNAME": "u", "SN_PASSWORD": ""}, "SN_USERNAME", "SN_PASSWORD")


def test_check_pdi_url_accepts_the_allowed_pdi() -> None:
    assert check_pdi_url(f"https://{PDI}", PDI) == PDI
    assert check_pdi_url(f"https://{PDI.upper()}/", PDI) == PDI


@pytest.mark.parametrize(
    "url",
    [
        f"http://{PDI}",  # not https
        "https://acme.service-now.com",  # a company instance
        "https://dev000002.service-now.com",  # a different PDI
        f"https://user:pw@{PDI}",  # credentials in the URL
        f"https://{PDI}:8443",  # port
        f"https://{PDI}/api/now/table/incident",  # path
        f"https://{PDI}.evil.example",  # look-alike
    ],
)
def test_check_pdi_url_rejects_everything_else(url: str) -> None:
    with pytest.raises(SettingsError):
        check_pdi_url(url, PDI)
