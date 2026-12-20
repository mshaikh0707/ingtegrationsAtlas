import pytest
from atlas.llm.embed import embed


@pytest.mark.network  # downloads the model on first use
def test_similar_texts_score_higher():
    a, b, c = embed(["isolate an infected host", "quarantine a compromised device", "banana bread"])
    assert len(a) == 384

    def dot(x, y):
        return sum(i * j for i, j in zip(x, y, strict=True))

    assert dot(a, b) > dot(a, c)
