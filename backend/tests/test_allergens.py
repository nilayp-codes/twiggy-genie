from app.allergens import normalise_allergens


def test_aliases_map_to_dataset_vocabulary() -> None:
    raw = ["peanuts", "nuts", "tree nuts", "Tree-Nut", "prawn", "shrimp", "crab", "milk", "lactose", "wheat", "eggs"]
    assert normalise_allergens(raw) == ["peanut", "tree_nut", "shellfish", "dairy", "gluten", "egg"]


def test_known_tags_pass_through_and_duplicates_drop() -> None:
    assert normalise_allergens(["soy", "SOY", " soy "]) == ["soy"]


def test_unknown_is_kept_lowercased() -> None:
    assert normalise_allergens(["Mustard"]) == ["mustard"]


def test_blank_entries_dropped() -> None:
    assert normalise_allergens(["", "  "]) == []
