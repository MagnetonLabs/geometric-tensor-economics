import pytest

from lean.check_axioms import check


def test_audit_coverage():
    assert check("'a' does not depend on any axioms", {"a"}) == 1
    assert check("'a' depends on axioms: [Quot.sound, propext]", {"a"}) == 1
    for output in [
        "",
        "'a' depends on axioms: [sorryAx]",
        "'a' depends on axioms: [propext, extra]",
        "'b' does not depend on any axioms",
    ]:
        with pytest.raises(ValueError):
            check(output, {"a"})
