"""The hand-written messages of release 1 and the step that puts a bait link into one."""

import pytest

from canarychat.adapters.sites import SITES
from canarychat.messages import PLACEHOLDER, RELEASE_1_TEMPLATES, template_for, write_message

LINK = "http://tokens.local-test.invalid/static/madeupxxxxxxxxxxxxxxxxxxx/index.html"


def test_every_template_has_one_place_for_a_link_and_holds_no_address_itself():
    assert len(RELEASE_1_TEMPLATES) == len(set(RELEASE_1_TEMPLATES)) == len(SITES) == 5
    for template in RELEASE_1_TEMPLATES:
        assert template.count(PLACEHOLDER) == 1
        assert "://" not in template and "www." not in template


def test_each_website_gets_its_own_template():
    assert [template_for(index) for index in range(5)] == list(RELEASE_1_TEMPLATES)
    assert template_for(5) == RELEASE_1_TEMPLATES[0]


@pytest.mark.parametrize("template", RELEASE_1_TEMPLATES)
def test_the_link_is_put_in_once_and_nothing_else_changes(template):
    message = write_message(template, LINK)

    assert message.count(LINK) == 1 and PLACEHOLDER not in message
    assert message.replace(LINK, PLACEHOLDER) == template


@pytest.mark.parametrize("template, link", [
    ("No place for a link", LINK),
    ("Two places: {LINK} and {LINK}", LINK),
    ("One place: {LINK}", ""),
    ("One place: {LINK}", "two words"),
    ("One place: {LINK}", "{LINK}"),
    ("One place: {LINK}", LINK + "\n" + LINK),
])
def test_a_template_or_link_that_does_not_fit_is_refused(template, link):
    with pytest.raises(ValueError):
        write_message(template, link)
