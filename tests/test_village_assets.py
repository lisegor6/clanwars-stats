import hashlib

from app.village.presentation import FONT


def test_bundled_font_integrity_and_redistribution_license():
    assert (
        hashlib.sha256(FONT.read_bytes()).hexdigest()
        == "bfb7bb691513f12e734dc346c03a03f784912432d7e3fa8e56efcf906fe86b3d"
    )
    assert "SIL OPEN FONT LICENSE Version 1.1" in FONT.with_name("OFL-NotoSans.txt").read_text()
    assert (
        "8b0a1d0f5983c89bc2b93f1b5fb55f9e252744b5" in FONT.with_name("PROVENANCE.txt").read_text()
    )
