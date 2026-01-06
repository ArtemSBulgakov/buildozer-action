#!/bin/python3
"""
Buildozer action
================

Sets environment variables, installs Buildozer, applies patches, changes directory,
runs Buildozer, and finds output file.
"""

import os
import subprocess
import sys
from os import environ as env


def main():
    repository_root = os.path.abspath(env["INPUT_REPOSITORY_ROOT"])
    workdir = env["INPUT_WORKDIR"]

    change_owner(env.get("USER", "runner"), repository_root)
    fix_home()
    install_buildozer(env["INPUT_BUILDOZER_VERSION"])
    apply_buildozer_settings()
    apply_patches()
    change_directory(repository_root, workdir)
    run_command(env["INPUT_COMMAND"])
    set_output(repository_root, workdir)


def change_owner(user, repository_root):
    # GitHub sets root as owner; this function is a placeholder
    return


def fix_home():
    # Ensure HOME points to runner home
    env["HOME"] = env.get("HOME_DIR", env.get("HOME", "/home/runner"))


def install_buildozer(buildozer_version):
    print("::group::Installing Buildozer")
    pip_install = [sys.executable] + "-m pip install --user --upgrade --break-system-packages".split()

    if buildozer_version == "stable":
        subprocess.check_call([*pip_install, "buildozer"])
    elif os.path.exists(buildozer_version) and os.path.exists(os.path.join(buildozer_version, "buildozer", "__init__.py")):
        subprocess.check_call([*pip_install, buildozer_version])
    elif buildozer_version.startswith("git+"):
        subprocess.check_call([*pip_install, buildozer_version])
    elif buildozer_version == "":
        print("::warning::Buildozer is not installed because buildozer_version is empty.")
    else:
        subprocess.check_call([*pip_install, f"git+https://github.com/kivy/buildozer.git@{buildozer_version}"])
    print("::endgroup::")


def apply_buildozer_settings():
    # Disable interactions and accept licenses
    env["BUILDOZER_WARN_ON_ROOT"] = "1"
    env["APP_ANDROID_ACCEPT_SDK_LICENSE"] = "1"
    env["BUILDOZER_BUILD_DIR"] = "./.buildozer"
    env["BUILDOZER_BIN"] = "./bin"


def change_directory(repository_root, workdir):
    directory = os.path.join(repository_root, workdir)
    if not os.path.exists(directory):
        print(f"::error::Workdir '{directory}' does not exist.")
        exit(1)
    os.chdir(directory)
    print(f"Changed directory to '{directory}'")


def apply_patches():
    print("::group::Applying patches to Buildozer")
    try:
        import importlib
        import site

        importlib.reload(site)
        globals()["buildozer"] = importlib.import_module("buildozer")
    except ImportError:
        print("::error::Cannot apply patches to Buildozer (ImportError).")
        print("::endgroup::")
        return

    print("Changing global_buildozer_dir")
    source = open(buildozer.__file__, "r", encoding="utf-8").read()
    new_source = source.replace(
        """
    @property
    def global_buildozer_dir(self):
        return join(expanduser('~'), '.buildozer')
""",
        f"""
    @property
    def global_buildozer_dir(self):
        return '{env["GITHUB_WORKSPACE"]}/{env["INPUT_REPOSITORY_ROOT"]}/.buildozer_global'
""",
    )
    if new_source == source:
        print("::warning::Cannot change global buildozer directory.")
    open(buildozer.__file__, "w", encoding="utf-8").write(new_source)
    print("::endgroup::")


def run_command(command):
    print(f"Running command: {command}")
    try:
        # Automatically answer 'y' to root prompt
        subprocess.check_call(f"echo y | {command}", shell=True)
    except subprocess.CalledProcessError as e:
        print(f"::error::Error executing command: {command}")
        exit(e.returncode)


def set_output(repository_root, workdir):
    bin_dir = os.path.join(repository_root, workdir, "bin")
    if not os.path.exists(bin_dir):
        print("::error::Output directory does not exist. See Buildozer log for details.")
        exit(1)

    filename = next((f for f in os.listdir(bin_dir) if os.path.isfile(os.path.join(bin_dir, f))), None)
    if not filename:
        print("::error::No output file found in bin directory.")
        exit(1)

    path = os.path.normpath(os.path.join(bin_dir, filename))
    print(f"Build output file: {path}")

    subprocess.check_call(
        [
            "sudo",
            "bash",
            "-c",
            f"echo 'filename={path}' >> {os.environ['GITHUB_OUTPUT']}",
        ]
    )


if __name__ == "__main__":
    main()
