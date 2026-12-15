# This software is licensed under the "GPLv3" License as described in the "LICENSE" file,
# which should be included with this package. The terms are also available at
# http://www.gnu.org/licenses/gpl-3.0.html

"""Compare the folders of a group's files: which files they don't have in common.

A file counts as in common when the results group it with a file in each of the other folders,
whatever its name there, or when each other folder has a file at the same relative path with the
same content. The others are listed, aligned by their path relative to the compared folders.
"""

import filecmp
import os
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Set

from hscommon.jobprogress.job import nulljob
from hscommon.trans import tr

from core import fs


class Entry(NamedTuple):
    path: Path
    size: int


class Row(NamedTuple):
    #: The path relative to the compared folders, as the first folder holding it spells it.
    relative_path: str
    #: One per compared folder: the file there, or None.
    entries: List[Optional[Entry]]
    #: What the cells can't show ("Different size", "Different content"), or None.
    status: Optional[str]


def _key(relative: str) -> str:
    return os.path.normcase(relative)


def _base_folder(file) -> Path:
    # In the Folders scan type, the results' rows are folders themselves.
    return file.path if isinstance(file, fs.Folder) else file.folder_path


def list_files(root: Path, j=nulljob) -> Optional[Dict[str, Entry]]:
    """Every file below ``root``, by the normalised case of its relative path; None if ``root``
    can't be read. Links to folders and junctions aren't followed: they can lead back above."""
    found = {}
    pending = [root]
    try:
        os.scandir(root).close()
    except OSError:
        return None
    while pending:
        j.check_if_cancelled()
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not getattr(entry, "is_junction", lambda: False)():
                                pending.append(Path(entry.path))
                        elif entry.is_file():
                            path = Path(entry.path)
                            relative = str(path.relative_to(root))
                            found[_key(relative)] = Entry(path, entry.stat().st_size)
                    except OSError:
                        pass
        except OSError:
            pass
    return found


def same_content(paths: List[Path]) -> bool:
    try:
        return all(filecmp.cmp(paths[0], other, shallow=False) for other in paths[1:])
    except OSError:
        return False


class FolderComparison:
    """The folders of ``files``, a group's files in the order the results list them, compared.

    ``level`` 0 compares the folders the files are in; each level above compares their parents.
    """

    def __init__(self, files, results) -> None:
        self.files = list(files)
        self.results = results
        self.level = 0
        self.rows: List[Row] = []
        #: Per compared folder: how many files it holds, or None if it can't be read.
        self.file_counts: List[Optional[int]] = []
        #: How many files are in every folder with the same content, without the results
        #: grouping them: files the scan skipped, or compared by something other than content.
        self.same_content_count = 0

    def roots_at(self, level: int) -> Optional[List[Path]]:
        """The folders compared at ``level``, each once, in the files' order; None if a file has
        no folder that far up."""
        roots = []
        for file in self.files:
            base = _base_folder(file)
            if level > 0:
                parents = base.parents
                if level > len(parents):
                    return None
                base = parents[level - 1]
            if base not in roots:
                roots.append(base)
        return roots

    @property
    def roots(self) -> List[Path]:
        return self.roots_at(self.level)

    def can_go_up(self) -> bool:
        """Whether one level up still compares two folders or more, none inside another."""
        roots = self.roots_at(self.level + 1)
        if roots is None or len(roots) < 2:
            return False
        return not any(a != b and a in b.parents for a in roots for b in roots)

    def can_go_down(self) -> bool:
        return self.level > 0

    def column_names(self) -> List[str]:
        """Each compared folder's name, with as many of its parents as it takes to tell it from
        the others."""
        roots = self.roots
        depth = 1
        while True:
            names = [os.sep.join(root.parts[-depth:]) for root in roots]
            if len(set(names)) == len(names) or all(depth >= len(root.parts) for root in roots):
                return names
            depth += 1

    def _folders_holding(self, group, roots: List[Path]) -> Set[int]:
        held = set()
        for file in group:
            for i, root in enumerate(roots):
                if root == file.path or root in file.path.parents:
                    held.add(i)
        return held

    def compute(self, j=nulljob) -> None:
        roots = self.roots
        j = j.start_subjob([2, 1])
        j.start_job(len(roots), tr("Listing the folders"))
        listings = []
        for root in roots:
            listings.append(list_files(root, j))
            j.add_progress()
        self.file_counts = [None if listing is None else len(listing) for listing in listings]
        listings = [listing or {} for listing in listings]
        group_of_path = {}
        for group in self.results.groups:
            for file in group:
                group_of_path[os.path.normcase(str(file.path))] = group
        held_cache = {}

        def in_common(entry: Entry) -> bool:
            group = group_of_path.get(os.path.normcase(str(entry.path)))
            if group is None:
                return False
            held = held_cache.get(id(group))
            if held is None:
                held = held_cache[id(group)] = self._folders_holding(group, roots)
            return len(held) == len(roots)

        # A file the results pair with one in every other folder is accounted for, whatever its
        # name there; what is left is compared by path.
        listings = [{k: e for k, e in listing.items() if not in_common(e)} for listing in listings]
        # By folder, then name, so that a folder's files stay together.
        keys = sorted(set().union(*listings), key=lambda k: k.split(os.sep))
        rows = []
        to_compare = []
        for key in keys:
            entries = [listing.get(key) for listing in listings]
            present = [entry for entry in entries if entry is not None]
            first = next(i for i, entry in enumerate(entries) if entry is not None)
            relative = str(entries[first].path.relative_to(roots[first]))
            # Which folders lack the file, the empty cells already say; the status tells what
            # the cells can't: sizes that differ by less than they're rounded to, and content.
            status = None
            if len({entry.size for entry in present}) > 1:
                status = tr("Different size")
            elif len(present) == len(entries):
                # Bytes are read only where every folder has the file: one that a folder lacks
                # is listed anyway, and reading, say, two copies of a video would only delay it.
                to_compare.append((len(rows), relative, entries))
            rows.append(Row(relative, entries, status))
        identical = set()
        for index, relative, entries in j.iter_with_progress(to_compare, tr("Comparing files of the same size: %d/%d")):
            if same_content([entry.path for entry in entries]):
                identical.add(index)
            else:
                rows[index] = Row(relative, entries, tr("Different content"))
        self.same_content_count = len(identical)
        self.rows = [row for i, row in enumerate(rows) if i not in identical]

    def go_up(self) -> None:
        if self.can_go_up():
            self.level += 1

    def go_down(self) -> None:
        if self.can_go_down():
            self.level -= 1
