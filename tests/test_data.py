import pandas as pd
import pytest

from game_rec.data import interactions, read_events, split_pairs


@pytest.fixture
def pairs():
    # Grupos com afinidade diferente e sobreposição parcial.
    return pd.DataFrame(
        [
            (str(u), f"game-{i}", 0.0)
            for u in range(24)
            for i in range(12)
            if i // 6 == u % 2 or i == u % 12
        ],
        columns=["user_id", "title", "hours"],
    )


def test_contract_first_row_duplicates_and_invalid(tmp_path):
    path = tmp_path / "steam.csv"
    path.write_text(
        '123,"Game, One",purchase,1,0\n123,"Game, One",play,5,0\n123,"Game, One",play,5,0\n',
        encoding="utf-8",
    )
    events = read_events(path)
    assert len(events) == 3
    assert len(interactions(events)) == 1
    assert interactions(events).hours.iloc[0] == 5
    path.write_text("123,Game,play,-1,0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Contrato"):
        read_events(path)


def test_split_disjoint_stable_and_sparse_users(pairs):
    pairs = pd.concat([pairs, pd.DataFrame([("cold", "solo", 0.0)], columns=pairs.columns)])
    a = split_pairs(pairs)
    b = split_pairs(pairs.sample(frac=1, random_state=12))
    pd.testing.assert_frame_equal(a, b)
    assert not a.duplicated(["user_id", "title"]).any()
    assert a[a.user_id.eq("cold")].split.tolist() == ["train"]
    counts = a[~a.user_id.eq("cold")].groupby(["user_id", "split"]).size().unstack()
    assert counts.test.eq(1).all() and counts.validation.eq(1).all()
    assert counts.train.ge(3).all()
