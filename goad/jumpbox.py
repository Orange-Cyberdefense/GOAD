import tempfile
from goad.command.cmd_factory import CommandFactory
from goad.log import Log
from goad.utils import *
from goad.goadpath import GoadPath
from goad.sources_archive import SourcesArchive


class JumpBox:

    def __init__(self, instance, creation=False):
        self.lab_name = instance.lab_name
        self.instance_id = instance.instance_id
        self.instance_path = instance.instance_path
        self.provider = instance.provider
        self.ssh_key = self.get_jumpbox_key(creation)
        self.username = 'goad'
        self.command = CommandFactory.get_command()

        if not creation:
            self.ip = self.provider.get_jumpbox_ip(instance.ip_range)
            if self.ssh_key is None:
                Log.error('Missing ssh file JumpBox remote connection')
            elif os.path.isfile(self.ssh_key) is None:
                Log.error('Missing ssh file JumpBox remote connection')
            if self.ip is None:
                Log.error('Missing ip for JumpBox remote connection')
        else:
            self.ip = None

    def provision(self):
        script_name = self.provider.jumpbox_setup_script
        script_file = GoadPath.get_script_file(script_name)
        if not os.path.isfile(script_file):
            Log.error(f'script file: {script_file} not found !')
            return None
        self.run_script(script_file)

    def get_jumpbox_key(self, creation=False):
        return self.instance_path + os.path.sep + 'ssh_keys' + os.path.sep + 'ubuntu-jumpbox.pem'

    def ssh(self):
        ssh_cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key} {self.username}@{self.ip}"
        self.command.run_shell(ssh_cmd, project_path)

    def ssh_proxy(self, port):
        ssh_cmd = f"ssh -o StrictHostKeyChecking=no -D {port} -i {self.ssh_key} {self.username}@{self.ip}"
        self.command.run_shell(ssh_cmd, project_path)

    def run_script(self, script):
        ssh_cmd = f'ssh -o StrictHostKeyChecking=no -i {self.ssh_key} {self.username}@{self.ip} "bash -s" < {script}'
        self.command.run_shell(ssh_cmd, project_path)

    def sync_sources(self):
        """
        copy the local sources and the instance files to the jumpbox
        :return: True if the copy succeeds
        """
        if not Utils.is_valid_ipv4(self.ip):
            Log.error('Can not sync source jumpbox ip is invalid')
            return False

        archive_name = f'goad_sources_{self.instance_id}.tar.gz'
        with tempfile.TemporaryDirectory() as tmp_folder:
            archive_path = os.path.join(tmp_folder, archive_name)
            Log.info('Create archive of the local sources')
            SourcesArchive(self.instance_id, self.instance_path, self.lab_name).create(archive_path)
            Log.info(f'Copy sources to {self.username}@{self.ip}:~/GOAD/')
            scp_cmd = f'scp -o StrictHostKeyChecking=no -i {self.ssh_key} "{archive_path}" {self.username}@{self.ip}:{archive_name}'
            if not self.command.run_command(scp_cmd, project_path):
                Log.error('Error during the copy of the sources')
                return False
        return self.run_command(f'mkdir -p GOAD && tar -xzf {archive_name} -C GOAD && rm {archive_name}', '~')

    def run_command(self, command, path):
        ssh_cmd = f'ssh -t -o StrictHostKeyChecking=no -i {self.ssh_key} {self.username}@{self.ip} "cd {path} && {command}"'
        result = self.command.run_command(ssh_cmd, project_path)
        return result
