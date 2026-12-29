import pytest

from grantworkflow.jats import UnreadableArticle
from grantworkflow.models import Location


def texts(paper):
    return {str(p.location): p.text for p in paper.paragraphs}


def test_details(paper):
    p = paper("all_agencies")
    assert p.title == "Scent and giving"
    assert p.authors == ("Ada B. Example", "Boris De La Sample")
    assert p.affiliations == ("Department of Psychology, Example State University, Sampleton, EX 00001",)
    assert p.published == "2023-03-14"
    assert p.has_body


def test_partial_date(load_fixture):
    from grantworkflow.jats import parse_article

    xml = load_fixture("papers/all_agencies.xml").replace(b"<day>14</day><month>3</month>", b"")
    xml = xml.replace(b"<month>4</month><year>2023</year>", b"<month>4</month><year>2024</year>")
    p = parse_article(xml, pmcid="PMC1", version=1, source_url="https://example.org")
    assert p.published == "2023"


def test_paragraphs_have_sections_and_numbers(paper):
    found = texts(paper("all_agencies"))
    assert found["Abstract, paragraph 1"] == "A synthetic paper written for tests."
    assert found["Introduction, paragraph 1"] == "We asked whether scent changes giving (1)."
    assert found["Materials and Methods / Statistics, paragraph 2"] == "All tests were “two-sided”."
    assert found["Results / Table 1, paragraph 1"] == "Giving by group."
    assert found["Results / Table 1, paragraph 3"] == "Scent | .048"
    assert "Acknowledgments / Author contributions, paragraph 1" in found
    assert not any("GM999999" in text for text in found.values()), "references must be left out"


def test_locations_are_unique_when_section_titles_repeat(load_fixture):
    from grantworkflow.jats import parse_article

    xml = load_fixture("papers/all_agencies.xml").replace(
        b"</body>", b"<sec><title>Results</title><p>More.</p></sec></body>"
    )
    p = parse_article(xml, pmcid="PMC1", version=1, source_url="https://example.org")
    locations = [q.location for q in p.paragraphs]
    assert len(locations) == len(set(locations))
    assert p.paragraphs[[q.text for q in p.paragraphs].index("More.")].location == Location("Results", 2)


def test_text_before_the_first_section(load_fixture):
    from grantworkflow.jats import parse_article

    xml = load_fixture("papers/all_agencies.xml").replace(b"<body>", b"<body><p>Opening.</p>")
    found = texts(parse_article(xml, pmcid="PMC1", version=1, source_url="x"))
    assert found["Main text, paragraph 1"] == "Opening."
    assert "Introduction, paragraph 1" in found


def test_paragraph_containing_a_table_is_not_repeated(load_fixture):
    from grantworkflow.jats import parse_article

    xml = load_fixture("papers/all_agencies.xml").replace(
        b"</body>", b"<p>Before <fig><caption><p>Legend.</p></caption></fig>after.</p></body>"
    )
    found = [q.text for q in parse_article(xml, pmcid="PMC1", version=1, source_url="x").paragraphs]
    assert "Before after." in found and found.count("Legend.") == 1


def test_tagged_funding(paper):
    p = paper("several_awards")
    assert [(f.funder, f.number) for f in p.funding][2] == ("Simons Foundation (SF)", "U24GM900003")
    assert len(p.funding) == 4


def test_older_funder_tagging(load_fixture):
    from grantworkflow.jats import parse_article

    xml = load_fixture("papers/no_references.xml").replace(
        b"</article-meta>",
        b"<funding-group><award-group><funding-source>U.S. Department of Energy (DOE)"
        b'<named-content content-type="funder-id">100000015</named-content></funding-source>'
        b"<award-id>DE-SC0090001</award-id></award-group></funding-group></article-meta>",
    )
    [tag] = parse_article(xml, pmcid="PMC1", version=1, source_url="x").funding
    assert tag.funder == "U.S. Department of Energy (DOE)"


def test_abstract_only(paper):
    p = paper("abstract_only")
    assert not p.has_body
    assert p.paragraphs


def test_notices(paper):
    assert paper("correction").notices == ("correction forward: 10.9999/synthetic.fix",)
    assert paper("all_agencies").notices == ()


def test_malicious_and_broken_xml_are_rejected(paper):
    from grantworkflow.jats import parse_article

    with pytest.raises(UnreadableArticle):
        paper("malicious")
    for xml in (b"<article>", b"", b"<html/>"):
        with pytest.raises(UnreadableArticle):
            parse_article(xml, pmcid="PMC1", version=1, source_url="x")
