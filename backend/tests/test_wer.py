from eval.wer import normalize, wer


def test_wer_counts():
    e = wer("the cat sat on the mat", "the cat sat on mat")
    assert (e.substitutions, e.deletions, e.insertions, e.reference_length) == (0, 1, 0, 6)
    e = wer("hello world", "hello big wide world")
    assert e.insertions == 2 and abs(e.rate - 1.0) < 1e-9
    assert wer("a b c", "a x c").substitutions == 1
    assert wer("", "").rate == 0


def test_normalisation_ignores_case_punctuation_keeps_numbers():
    assert wer("Hello, World!", "hello world").rate == 0
    assert normalize("The total is $4,250.75.") == "the total is $4250.75"
    assert wer("It costs $4,250.75", "It costs $4,250.75.").rate == 0
    assert wer("It costs $4,250.75", "It costs $4,350.75").rate > 0
    assert wer("Hello, World!", "hello world", normalise=False).rate > 0


def test_arabic_normalisation():
    assert wer("أَهْلاً وَسَهْلاً", "اهلا وسهلا", "ar").rate == 0
    assert wer("مدرسة", "مدرسه", "ar").rate == 0
    assert wer("في ١٢ يناير", "في 12 يناير", "ar").rate == 0


def test_cer_for_chinese():
    e = wer("今天天气很好", "今天天汽很好", "zh")
    assert e.reference_length == 6 and e.substitutions == 1
