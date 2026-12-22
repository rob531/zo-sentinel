"""The landing page's join form must follow the live Clerk sign_up_mode.

In public mode Clerk rejects waitlist joins ("waitlist_not_accepting_entries"),
so a landing page that always leads with the waitlist form is a dead end.
"""
import pathlib

HTML = (pathlib.Path(__file__).resolve().parents[1] / "app/static/landing.html").read_text(encoding="utf-8")


def test_join_form_is_chosen_from_clerk_mode():
    assert "userSettings.signUp.mode" in HTML
    assert "mode==='waitlist' ? 'waitlist' : mode==='public' ? 'signup' : ''" in HTML
    for component in ("mountSignUp", "mountWaitlist", "mountSignIn"):
        assert HTML.count(f"window.Clerk.{component}(") == 1


def test_every_auth_container_starts_hidden():
    for view in ("signup", "waitlist", "signin"):
        assert f'<div id="{view}" class="hide"></div>' in HTML


def test_oauth_return_reopens_the_form_that_started_it():
    assert "am_auth_view" in HTML and "location.hash.indexOf('#/')===0" in HTML
