import pytest

from hscommon.testutil import eq_

from core.tests.base import GetTestGroups, TestApp

# GetTestGroups() gives two groups: "foo bar" (reference), "bar bleh" and "foo bleh"; then two
# "ibabtu". The "foo" filter shows the first group, in which "bar bleh" doesn't match it.
REF, OUTSIDE, MATCHING, OTHER_REF, OTHER_DUPE = range(5)


@pytest.fixture
def tapp():
    tapp = TestApp()
    tapp.objects, _, groups = GetTestGroups()
    tapp.app.results.groups = groups
    tapp.app.apply_filter("foo")
    tapp.rtable.refresh()
    return tapp


def file(tapp, index):
    return tapp.objects[index]


def row_of(tapp, index):
    return next(row for row in tapp.rtable if row._dupe is file(tapp, index))


class TestBlocked:
    def test_only_markable_files_outside_the_filter(self, tapp):
        results = tapp.app.results
        assert results.filter_blocks_marking(file(tapp, OUTSIDE))
        assert not results.filter_blocks_marking(file(tapp, MATCHING))
        assert not results.filter_blocks_marking(file(tapp, REF))

    def test_not_in_a_group_the_filter_hides(self, tapp):
        assert not tapp.app.results.filter_blocks_marking(file(tapp, OTHER_DUPE))
        assert not tapp.app.results.allow_marking(file(tapp, OTHER_DUPE))
        assert not tapp.app.results.is_markable(file(tapp, OTHER_DUPE))

    def test_not_without_a_filter(self, tapp):
        tapp.app.apply_filter("")
        assert not tapp.app.results.filter_blocks_marking(file(tapp, OUTSIDE))

    def test_space_never_allows(self, tapp):
        app = tapp.app
        app.selected_dupes = [file(tapp, OUTSIDE)]
        app.toggle_selected_mark_state()
        assert not app.results.is_marked(file(tapp, OUTSIDE))
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))


class TestAllowed:
    def test_row_allows_marking(self, tapp):
        row = row_of(tapp, OUTSIDE)
        assert row.marking_blocked_by_filter
        assert not row.markable
        row.allow_marking()
        assert not row.marking_blocked_by_filter
        assert row.allowed_outside_filter
        assert row.markable
        assert not row.marked
        row.marked = True
        assert row.marked

    def test_marked_is_acted_on_and_counted(self, tapp):
        results = tapp.app.results
        results.allow_marking(file(tapp, OUTSIDE))
        results.mark(file(tapp, OUTSIDE))
        eq_(results.mark_count, 1)
        eq_("1 / 2 (1.00 KB / 1.01 KB) duplicates marked. filter: foo", results.stat_line)
        acted_on = []
        results.perform_on_marked(acted_on.append, False)
        eq_(acted_on, [file(tapp, OUTSIDE)])

    def test_in_the_duplicates_only_list(self, tapp):
        results = tapp.app.results
        eq_(results.dupes, [file(tapp, MATCHING)])
        results.allow_marking(file(tapp, OUTSIDE))
        eq_(set(results.dupes), {file(tapp, OUTSIDE), file(tapp, MATCHING)})

    def test_shows_a_mark_the_filter_hid(self, tapp):
        app = tapp.app
        app.apply_filter("")
        app.results.mark(file(tapp, OUTSIDE))
        app.apply_filter("foo")
        assert not app.results.is_marked(file(tapp, OUTSIDE))
        app.results.allow_marking(file(tapp, OUTSIDE))
        assert app.results.is_marked(file(tapp, OUTSIDE))

    def test_space_marks_and_unmarks_once_allowed(self, tapp):
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.selected_dupes = [file(tapp, OUTSIDE), file(tapp, MATCHING)]
        app.toggle_selected_mark_state()
        assert app.results.is_marked(file(tapp, OUTSIDE))
        app.toggle_selected_mark_state()
        assert not app.results.is_marked(file(tapp, OUTSIDE))
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))


class TestTakenBack:
    def test_by_unmarking(self, tapp):
        row = row_of(tapp, OUTSIDE)
        row.allow_marking()
        row.marked = True
        row.marked = False
        assert row.marking_blocked_by_filter
        assert not row.allowed_outside_filter
        eq_(tapp.app.results.dupes, [file(tapp, MATCHING)])

    def test_by_mark_none_marked_or_not(self, tapp):
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.mark_none()
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.results.mark(file(tapp, OUTSIDE))
        app.mark_none()
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))
        eq_(app.results.mark_count, 0)

    def test_invert_unmarks_and_takes_back_the_marked(self, tapp):
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.results.mark(file(tapp, OUTSIDE))
        app.mark_invert()
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))
        assert app.results.is_marked(file(tapp, MATCHING))

    def test_invert_and_mark_all_mark_the_unmarked(self, tapp):
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.mark_invert()
        assert app.results.is_marked(file(tapp, OUTSIDE))
        app.mark_none()
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.mark_all()
        assert app.results.is_marked(file(tapp, OUTSIDE))
        eq_(app.results.mark_count, 2)

    def test_by_a_new_filter(self, tapp):
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.results.mark(file(tapp, OUTSIDE))
        app.apply_filter("foo")
        assert app.results.filter_blocks_marking(file(tapp, OUTSIDE))
        eq_(app.results.mark_count, 0)

    def test_kept_marked_by_clearing_the_filter(self, tapp):
        # Like any mark the filter hides, it stays for when the filter is cleared.
        app = tapp.app
        app.results.allow_marking(file(tapp, OUTSIDE))
        app.results.mark(file(tapp, OUTSIDE))
        app.apply_filter("")
        assert app.results.is_marked(file(tapp, OUTSIDE))

    def test_kept_for_a_file_that_could_not_be_acted_on(self, tapp):
        results = tapp.app.results
        results.allow_marking(file(tapp, OUTSIDE))
        results.mark(file(tapp, OUTSIDE))
        results.mark(file(tapp, MATCHING))

        def fail_outside(f):
            if f is file(tapp, OUTSIDE):
                raise OSError("in use")

        results.perform_on_marked(fail_outside, True)
        eq_([dupe for dupe, _ in results.problems], [file(tapp, OUTSIDE)])
        assert results.is_allowed_outside_filter(file(tapp, OUTSIDE))
        assert results.is_marked(file(tapp, OUTSIDE))

    def test_by_making_it_the_reference(self, tapp):
        results = tapp.app.results
        results.allow_marking(file(tapp, OUTSIDE))
        results.make_ref(file(tapp, OUTSIDE))
        assert not results.is_allowed_outside_filter(file(tapp, OUTSIDE))


class TestReferences:
    @pytest.fixture
    def tapp(self, tapp):
        # The "bleh" filter matches both duplicates of the first group, not its reference.
        tapp.app.options["allow_marking_refs"] = True
        tapp.app.apply_filter("bleh")
        return tapp

    def test_allowed_then_marked_then_taken_back(self, tapp):
        results = tapp.app.results
        ref = file(tapp, REF)
        assert results.filter_blocks_marking(ref)
        assert not results.is_ref_markable(ref)
        results.allow_marking(ref)
        assert results.mark_ref(ref)
        eq_(results.marked_refs, [ref])
        results.unmark_ref(ref)
        assert results.filter_blocks_marking(ref)

    def test_not_with_reference_marking_off(self, tapp):
        tapp.app.options["allow_marking_refs"] = False
        assert not tapp.app.results.filter_blocks_marking(file(tapp, REF))
