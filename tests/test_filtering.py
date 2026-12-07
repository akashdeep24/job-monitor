"""Keyword, experience, and location rules shared by both monitors."""

from app.schemas.job import RawOpportunity
from app.services.filtering_service import FilteringService

from tests.helpers import sample_profile, sample_settings


def evaluate(text: str, **settings_overrides):
    service = FilteringService(sample_profile(), sample_settings(**settings_overrides))
    draft = RawOpportunity(
        source="linkedin_post",
        url="https://www.linkedin.com/posts/example-user_hiring",
        description=text,
    )
    return service.evaluate(draft)


def test_matches_react_native_and_does_not_promote_to_senior():
    decision = evaluate("Looking for React Native Developers in Bangalore. 4 years.")
    assert decision.accept
    assert decision.title == "React Native Developer"


def test_matches_senior_title_when_the_post_says_senior():
    decision = evaluate("We are hiring a Senior React Native Developer in Pune. 5 years experience.")
    assert decision.accept
    assert decision.title == "Senior React Native Developer"


def test_matches_backend_engineer_variation_and_python_plural():
    backend = evaluate("Looking for Backend Engineers in Noida. Experience: 4 years.")
    python = evaluate("Hiring Python Developers. Location: Hyderabad. 3-6 years.")
    django = evaluate("Django Developer hiring in Mumbai. 4 yrs.")
    assert backend.accept and backend.title == "Backend Developer"
    assert python.accept and python.title == "Python Developer"
    assert django.accept and django.title == "Django Developer"


def test_matches_full_stack_variation():
    decision = evaluate("Full-stack developer needed in Mumbai. 4 years experience.")
    assert decision.accept
    assert decision.title == "Full Stack Developer"


def test_rejects_unrelated_title():
    decision = evaluate("Java Developer opening in Noida. 4 years experience.")
    assert not decision.accept
    assert decision.reason == "title_not_relevant"


def test_experience_inside_preferred_range():
    decision = evaluate("Python Developer in Delhi. Experience: 3-5 years.")
    assert decision.accept
    assert "3" in decision.experience and "5" in decision.experience


def test_experience_range_must_overlap():
    assert evaluate("Python Developer in Delhi. 4 years experience.").accept
    assert evaluate("Python Developer in Delhi. 2-4 years.").accept
    assert not evaluate("Python Developer in Delhi. 8+ years experience.").accept
    assert not evaluate("Python Developer in Delhi. 1-2 years experience.").accept
    assert not evaluate("Python Developer in Pune. Up to 2 years.").accept


def test_missing_experience_is_kept_as_unspecified():
    decision = evaluate("Hiring a Python Developer in Noida. Join our backend team.")
    assert decision.accept
    assert decision.experience == "unspecified"
    assert decision.reason == "relevant"


def test_internship_without_a_matching_range_is_rejected():
    decision = evaluate("Python Developer internship in Noida.")
    assert not decision.accept
    assert decision.reason == "experience_out_of_range"


def test_gurgaon_is_excluded():
    decision = evaluate("Hiring Python Developer. Location: Gurgaon. 4 years.")
    assert not decision.accept
    assert decision.reason == "excluded_location"


def test_gurugram_is_the_same_exclusion():
    decision = evaluate("Python Developer role based in Gurugram. 5 years experience.")
    assert not decision.accept
    assert decision.reason == "excluded_location"


def test_remote_role_is_kept_when_headquarters_are_in_gurgaon():
    decision = evaluate(
        "Python Developer. The company is headquartered in Gurgaon. "
        "This position is Remote – India. 4 years experience."
    )
    assert decision.accept
    assert decision.location == "Remote – India"


def test_hybrid_gurgaon_is_excluded():
    decision = evaluate("Hybrid Python Developer role in Gurgaon. 4 years.")
    assert not decision.accept
    assert decision.reason == "excluded_location"


def test_delhi_and_noida_are_not_excluded():
    delhi = evaluate("Python Developer in Delhi. 4 years experience.")
    noida = evaluate("Looking for Backend Engineers in Noida. 5 years.")
    assert delhi.accept
    assert delhi.location == "Delhi"
    assert noida.accept
    assert noida.location == "Noida"


def test_new_delhi_is_not_labeled_as_delhi_twice():
    decision = evaluate("Python Developer, New Delhi. 4 years.")
    assert decision.accept
    assert decision.location == "New Delhi"


def test_unknown_location_is_kept():
    decision = evaluate("We are hiring a Django Developer. 4 years of experience required.")
    assert decision.accept
    assert decision.location == "unknown"


def test_remote_can_be_turned_off():
    decision = evaluate(
        "Python Developer. Remote – India. 4 years.",
        remote_enabled=False,
    )
    assert not decision.accept
    assert decision.reason == "remote_disabled"


def test_indian_city_still_matches_when_remote_is_disabled():
    decision = evaluate("Python Developer in Pune. 4 years.", remote_enabled=False)
    assert decision.accept
    assert decision.location == "Pune"
