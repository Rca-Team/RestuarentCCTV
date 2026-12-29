import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.detector import Detection  # noqa: E402
from app.tracker import SimpleTracker  # noqa: E402


def box(x, y):
    return Detection(x - 20, y - 20, x + 20, y + 20)


def test_standing_box_is_taller_than_a_seated_guest():
    from app.pipeline import standing_box
    seated = Detection(100, 100, 180, 230)   # aspect 1.6
    waiter = Detection(100, 40, 190, 280)    # aspect 2.7
    assert standing_box(seated, 2.05) is False
    assert standing_box(waiter, 2.05) is True
    assert standing_box(waiter, 0) is False


def test_foot_anchor_uses_feet_not_the_box_centre():
    from app.pipeline import guest_anchor_points
    # A foreground guest on an angled camera: the box centre sits over the table behind.
    guest = Detection(900, 400, 1000, 710, conf=0.9)
    assert guest_anchor_points(guest, "foot") == [(950, 710)]
    centre_pts = guest_anchor_points(guest, "center")
    assert (950, 555) in centre_pts
    assert (950, 710) in centre_pts


def test_duplicate_person_boxes_overlap():
    from app.pipeline import box_iou, drop_duplicate_people, same_person
    a = Detection(100, 100, 180, 220, conf=0.9)
    same = Detection(108, 104, 176, 216, conf=0.4)
    other = Detection(300, 100, 380, 220, conf=0.8)
    # A tight box sitting inside a larger box on the same guest.
    nested = Detection(118, 120, 162, 190, conf=0.5)
    assert box_iou(a, same) >= 0.45
    assert box_iou(a, other) == 0
    assert same_person(a, nested)
    kept = drop_duplicate_people([same, nested, other, a])
    assert len(kept) == 2
    assert kept[0] is a


def test_ids_stable_while_moving():
    tr = SimpleTracker()
    a, b = tr.update([box(100, 100), box(400, 300)])
    ida, idb = a.track_id, b.track_id
    assert ida != idb
    for step in range(1, 20):
        out = tr.update([box(100 + step * 4, 100), box(400, 300 + step * 3)])
    assert out[0].track_id == ida and out[1].track_id == idb


def test_survives_short_dropout_and_new_person_gets_new_id():
    tr = SimpleTracker(max_missed=5)
    first = tr.update([box(100, 100)])[0].track_id
    for _ in range(3):
        tr.update([])  # detector missed the person
    again = tr.update([box(102, 101)])[0].track_id
    assert again == first
    third = tr.update([box(102, 101), box(600, 400)])
    assert third[1].track_id not in (first,)


def test_track_expires_after_long_absence():
    tr = SimpleTracker(max_missed=2)
    first = tr.update([box(100, 100)])[0].track_id
    for _ in range(5):
        tr.update([])
    assert tr.update([box(100, 100)])[0].track_id != first


def test_missed_person_is_kept_alive_for_a_few_frames():
    from app.detector import Detection
    from app.tracker import SimpleTracker
    tr = SimpleTracker()
    for _ in range(5):
        out = tr.update([Detection(100, 100, 160, 220)])
    assert len(out) == 1
    for _ in range(3):                      # detector misses him for 3 frames
        out = tr.update([])
        assert len(out) == 1 and out[0].track_id == 1
    for _ in range(20):                     # truly gone -> no ghost forever
        out = tr.update([])
    assert out == []
