import fnmatch
import io
import os
import tarfile
from goad.goadpath import GoadPath
from goad.utils import Utils

# not needed on the jumpbox
EXCLUDED = ['.git', 'docs', 'workspace']
# bigger files are not text files
MAX_TEXT_SIZE = 5 * 1024 * 1024


class SourcesArchive:
    """
    Archive of the local sources and of the instance, to copy them on the jumpbox.
    Only use python, to work on every os.
    """

    def __init__(self, instance_id, instance_path, lab_name):
        self.project_path = os.path.normpath(GoadPath.get_project_path())
        self.instance_id = instance_id
        self.instance_path = instance_path
        # the lab in use is always copied, .gitignore contains some labs
        self.ignored = [pattern for pattern in self._read_gitignore() if pattern != f'ad/{lab_name}']

    def _read_gitignore(self):
        gitignore = os.path.join(self.project_path, '.gitignore')
        if not os.path.isfile(gitignore):
            return []
        with open(gitignore, 'r', encoding='utf-8') as f:
            return [line.strip().strip('/') for line in f if line.strip() and not line.startswith('#')]

    def _is_ignored(self, path):
        if path in EXCLUDED:
            return True
        # like git : a pattern with a folder is relative to the project, else it matches at every level
        name = path.split('/')[-1]
        return any(fnmatch.fnmatch(path if '/' in pattern else name, pattern) for pattern in self.ignored)

    def _project_files(self):
        for folder, subfolders, files in os.walk(self.project_path):
            relative = os.path.relpath(folder, self.project_path).replace(os.path.sep, '/')
            prefix = '' if relative == '.' else relative + '/'
            subfolders[:] = [name for name in subfolders if not self._is_ignored(prefix + name)]
            for name in files:
                if not self._is_ignored(prefix + name):
                    yield os.path.join(folder, name), prefix + name

    def _instance_files(self):
        # the provider folder is not copied : it contains the disks of the vms
        remote_path = f'workspace/{self.instance_id}/'
        for name in Utils.list_files(self.instance_path):
            yield os.path.join(self.instance_path, name), remote_path + name
        ssh_keys = os.path.join(self.instance_path, 'ssh_keys')
        for name in Utils.list_files(ssh_keys):
            yield os.path.join(ssh_keys, name), remote_path + 'ssh_keys/' + name

    @staticmethod
    def _add(archive, source, name):
        info = archive.gettarinfo(source, name)
        info.uid = info.gid = 0
        info.uname = info.gname = ''
        if not info.isreg():
            archive.addfile(info)
            return
        with open(source, 'rb') as f:
            if Utils.is_windows() and info.size < MAX_TEXT_SIZE:
                content = f.read()
                if b'\0' not in content:
                    # git can convert the line endings on windows
                    content = content.replace(b'\r\n', b'\n')
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
            else:
                archive.addfile(info, f)

    def create(self, archive_path):
        with tarfile.open(archive_path, 'w:gz') as archive:
            for source, name in self._project_files():
                self._add(archive, source, name)
            for source, name in self._instance_files():
                self._add(archive, source, name)
