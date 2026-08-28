from corvid_retrieval.retrieval.rrf import fuse


def test_single_branch_keeps_order():
    result = fuse([([10, 20, 30], 1.0)], k=60)
    assert [i for i, _ in result] == [10, 20, 30]
    assert abs(result[0][1] - 1.0 / 61) < 1e-9


def test_overlap_boosts_score():
    result = dict(fuse([([1, 2, 3], 1.0), ([1, 2], 1.0)], k=60))
    assert result[1] > result[3]


def test_weights_matter():
    a = dict(fuse([([1, 2], 1.0), ([1], 0.0)], k=60))
    b = dict(fuse([([1, 2], 1.0), ([1], 2.0)], k=60))
    assert b[1] > a[1]


def test_empty_branches():
    assert fuse([], k=60) == []
    assert fuse([([], 1.0)], k=60) == []
