import pytest

from grantworkflow.grants import find_references
from grantworkflow.models import FUNDING_METADATA, Agency, Location, Paper, Paragraph, TaggedFunding


def make_paper(text="", *tags, section="Acknowledgments"):
    return Paper(
        "PMC1",
        1,
        "T",
        "https://example.org",
        paragraphs=(Paragraph(Location(section, 1), text),),
        funding=tuple(TaggedFunding(*t) for t in tags),
    )


def found(text="", *tags, **options):
    return [(r.agency, r.normalized) for r in find_references(make_paper(text, *tags, **options))]


NIH, NSF, DOD, DOE, NASA, USDA = Agency


@pytest.mark.parametrize(
    ("printed", "agency", "normalized"),
    [
        # NIH
        ("R01GM145811", NIH, "R01GM145811"),
        ("R01 GM 145811", NIH, "R01GM145811"),
        ("R35-GM136656", NIH, "R35GM136656"),
        ("5R01GM145811-03", NIH, "R01GM145811"),
        ("9 P41 GM103622", NIH, "P41GM103622"),
        ("1R01GM145811-01A1", NIH, "R01GM145811"),
        ("R35GM136656-S1", NIH, "R35GM136656"),
        ("R01 CA98765", NIH, "R01CA098765"),
        ("UL1TR001111", NIH, "UL1TR001111"),
        ("K99 HL–123456", NIH, "K99HL123456"),
        ("DP2 AI123456", NIH, "DP2AI123456"),
        ("U2C DK119886", NIH, "U2CDK119886"),
        ("ZIA AI001000", NIH, "ZIAAI001000"),
        # NSF
        ("NSF CBET-2133179", NSF, "2133179"),
        ("NSF grant 1748958", NSF, "1748958"),
        ("National Science Foundation Grant No. DMR 1332208", NSF, "1332208"),
        ("NSF award IOS–1546218", NSF, "1546218"),
        ("NSF grant no. 17-48958", NSF, "1748958"),
        ("NSF grant 0512345", NSF, "0512345"),
        # DoD
        ("W911NF-18-1-0212", DOD, "W911NF1810212"),
        ("W911NF18-1-0212", DOD, "W911NF1810212"),
        ("#W911NF-23-1-0119", DOD, "W911NF2310119"),
        ("N00014-18-1-2793", DOD, "N000141812793"),
        ("FA9550–19–1–0001", DOD, "FA95501910001"),
        ("W81XWH-19-1-0123", DOD, "W81XWH1910123"),
        ("HR0011-17-2-0001", DOD, "HR00111720001"),
        ("HDTRA1-16-1-0026", DOD, "HDTRA11610026"),
        # DoE
        ("DE-SC0019414", DOE, "DESC0019414"),
        ("DE-SC-0005042", DOE, "DESC0005042"),
        ("DE-SC 0001035", DOE, "DESC0001035"),
        ("DE-NA0003857", DOE, "DENA0003857"),
        ("DE-AC02-06CH11357", DOE, "DEAC0206CH11357"),
        ("DE-FG02-88ER13863", DOE, "DEFG0288ER13863"),
        # NASA
        ("80NSSC18K0001", NASA, "80NSSC18K0001"),
        ("80NSSC-18-K-0001", NASA, "80NSSC18K0001"),
        ("NNX15AB12G", NASA, "NNX15AB12G"),
        ("NNX-15AB12G", NASA, "NNX15AB12G"),
        ("NAS5-26555", NASA, "NAS526555"),
        # USDA
        ("2019-67013-29364", USDA, "20196701329364"),
        ("2019–67013–29364", USDA, "20196701329364"),
        ("USDA NIFA award 20196701329364", USDA, "20196701329364"),
        ("USDA agreement 58-3022-0-001", USDA, "5830220001"),
    ],
)
def test_supported_forms(printed, agency, normalized):
    assert found(f"This work was supported by {printed}.") == [(agency, normalized)]


@pytest.mark.parametrize(
    ("text", "agency"),
    [
        ("Supported by NIH grant R01 GM.", NIH),
        ("Supported by NIH grant R01 GM 123.", NIH),
        ("Supported by the Army Research Office under grant W911NF-21-1.", DOD),
        ("Supported by the Department of Energy (contract DE-SC001).", DOE),
        ("Supported by NSF grant 21331.", NSF),
        ("Supported by NASA grant 80NSSC18.", NASA),
        ("Supported by USDA award 2019-67013.", USDA),
    ],
)
def test_partial_numbers_are_kept_without_a_lookup_form(text, agency):
    assert found(text) == [(agency, None)]


@pytest.mark.parametrize("tag", ["R01 GM", "CAREER award", "see text"])
def test_malformed_tagged_number_is_kept(tag):
    [reference] = find_references(make_paper("", ("National Science Foundation (NSF)", tag)))
    assert (reference.printed, reference.normalized) == (tag, None)


@pytest.mark.parametrize(
    "text",
    [
        "We thank our colleagues for helpful comments in 2022.",
        "Funded by the NIH. The authors are at UCLA, Los Angeles, CA 90095.",
        "The NIH supplied GM12878 cells.",
        "Supported by NIH. Data are in GEO (accession GSE123456).",
        "Funding was approved in 2019-2021.",
    ],
)
def test_lookalikes_are_ignored(text):
    assert found(text) == []


def test_numbers_outside_funding_text_are_ignored():
    assert found("We grew GM12878 cells and strain W303.", section="Methods") == []
    assert found("Primer R01GM145811 was used.", section="Methods") == []
    assert found("Supported by R01GM145811.", section="Footnotes") == [(NIH, "R01GM145811")]


def test_short_nih_number_needs_nih_context():
    text = "We thank NIH (R01 GM 139245 and GM 79465) for financial support."
    assert found(text) == [(NIH, "R01GM139245"), (NIH, "GM079465")]
    assert found("Supported by the Pew Trust (GM 79465).")[0][0] is None


def test_nsf_number_named_before_its_funder():
    text = "Supported by grants 1748958 and 1332208 from the National Science Foundation."
    assert found(text) == [(NSF, "1748958"), (NSF, "1332208")]


def test_foreign_funders_are_not_mistaken_for_us_agencies():
    for text in [
        "Supported by the Swiss National Science Foundation (grant 1912345).",
        "Supported by the Swiss NSF (grant 1912345).",
        "Supported by the National Natural Science Foundation of China (grant 82025006).",
        "Supported by the National Science Foundation of China (grant 1912345).",
    ]:
        [reference] = find_references(make_paper(text))
        assert reference.agency is None and reference.funder_printed, text


def test_tagged_foreign_funder():
    [a, b] = find_references(
        make_paper("", ("Swiss National Science Foundation", "P2BEP3_191774 and P500PB_211097"))
    )
    assert (a.printed, b.printed) == ("P2BEP3_191774", "P500PB_211097")
    assert a.agency is None and a.funder_printed == "Swiss National Science Foundation"


def test_number_form_outweighs_a_wrongly_tagged_funder():
    assert found("", ("Simons Foundation (SF)", "U24GM129547")) == [(NIH, "U24GM129547")]


def test_two_numbers_in_one_tag():
    assert found("", ("National Science Foundation (NSF)", "DMR-1332208 and DMR-1829070")) == [
        (NSF, "1332208"),
        (NSF, "1829070"),
    ]
    tag = ("HHS | NIH | National Institute of General Medical Sciences (NIGMS)",)
    assert found("", (*tag, "R01 GM 145811 (award-id) GM137090-01")) == [
        (NIH, "R01GM145811"),
        (NIH, "GM137090"),
    ]


def test_duplicates_merge_and_keep_every_printed_form():
    paper = make_paper("Supported by NIH grant R01GM900001-03.", ("NIH", "R01 GM 900001"))
    [reference] = find_references(paper)
    assert [(m.printed, m.location) for m in reference.mentions] == [
        ("R01 GM 900001", FUNDING_METADATA),
        ("R01GM900001-03", Location("Acknowledgments", 1)),
    ]


def test_short_nih_number_merges_with_its_full_form():
    assert found("NIH grant GM900001 supported this.", ("NIH", "R01 GM 900001")) == [
        (NIH, "R01GM900001")
    ]


def test_mixed_real_world_sentence():
    text = (
        "This work was supported by the US Department of Energy, National Nuclear Security "
        "Administration, under Award No. DE-NA0003857, by the Gordon and Betty Moore Foundation "
        "through grant nos. GBMF3850 and GBMF9073, and by the NSF (grant no. NNCI-2025233)."
    )
    assert found(text) == [(DOE, "DENA0003857"), (None, None), (None, None), (NSF, "2025233")]


def test_fixture_papers(paper):
    assert {r.agency for r in find_references(paper("all_agencies"))} == set(Agency)
    assert len(find_references(paper("all_agencies"))) == 6
    assert find_references(paper("no_references")) == ()
    several = [(r.agency, r.normalized) for r in find_references(paper("several_awards"))]
    assert several == [
        (NIH, "R01GM900001"),
        (NSF, "2190001"),
        (NSF, "2190002"),
        (NIH, "U24GM900003"),
        (None, None),
        (None, None),
        (NIH, "GM090004"),
        (DOD, "W911NF2119001"),
    ]
    malformed = find_references(paper("malformed"))
    assert [(r.printed, r.normalized) for r in malformed] == [
        ("R01 GM", None),
        ("CAREER award", None),
        ("W911NF-21-1", None),
    ]


# --- Defects found on real papers ---


def test_statistics_in_a_footnote_are_not_grants():
    text = "The effect held, t(190) = 2.51, P = 0.013, and F(1, 2189) = 4.2."
    assert found(text, section="Footnotes") == []


def test_patents_in_competing_interests_are_not_grants():
    text = "The authors hold patents on toxins (US10704059) and receive NIH grant support."
    assert found(text, section="Acknowledgments / Competing interests") == []


def test_funder_in_an_earlier_sentence_is_not_used():
    text = (
        "K.A. was supported by the US DoE grant number DE-SC 0001035. "
        "Lipeng Chen was supported by Zhejiang Lab (No. 2021PE0AC02)."
    )
    assert found(text) == [(DOE, "DESC0001035"), (None, None)]


def test_abbreviations_do_not_end_a_sentence():
    text = "Supported by the U.S. National Science Foundation under Award No. 1911643 to S. Lee."
    assert found(text) == [(NSF, "1911643")]


def test_number_truncated_by_the_publisher_joins_its_full_form():
    paper = make_paper(
        "Supported by USDA Grants 2020-67017-30776 and 2020-67015-32330.",
        ("USDA", "020-67017- 30776"),
        ("USDA", "2020-67015-3233"),
    )
    references = find_references(paper)
    assert [r.normalized for r in references] == ["20206701730776", "20206701532330"]
    assert all(len(r.mentions) == 2 for r in references)


def test_label_is_not_part_of_the_number():
    paper = make_paper("Supported by the DFG, project ID 390715994.", ("DFG", "390715994"))
    [reference] = find_references(paper)
    assert len(reference.mentions) == 2


def test_nasa_centre_contract():
    assert found("under a contract with NASA (80NM0018D0004)") == [(NASA, "80NM0018D0004")]


@pytest.mark.parametrize("number", ["None", "N/A", "n.a.", " none "])
def test_placeholder_is_not_a_number(number):
    assert found("", ("CNRS", number)) == []
