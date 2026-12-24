import education


def test_callback_data_fits_telegram_and_keys_are_safe():
    for level, majors in education.MAJORS.items():
        assert level in education.LEVELS
        for key in [*majors, education.OTHER]:
            assert "." not in key and ":" not in key
            assert len(f"pf:mj:{level}.{key}".encode()) <= 64


def test_university_groups_cover_all_majors_once():
    keys = [k for _, majors in education.UNIVERSITY_GROUPS.values() for k in majors]
    assert len(keys) == len(set(keys)) == len(education.MAJORS["university"])
    assert all(education.group_of(k) for k in keys)
    for group in education.UNIVERSITY_GROUPS:
        assert len(f"pf:gr:{group}".encode()) <= 64


def test_old_stored_keys_still_exist():
    old = ("medicine dentistry pharmacy nursing midwifery lab physiotherapy surgical_tech anesthesia "
           "radiology public_health nutrition veterinary basic_sciences engineering social arts").split()
    assert set(old) <= set(education.MAJORS["university"])
