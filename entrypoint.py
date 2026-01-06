#!/bin/python3
"""
Buildozer action — venv-safe version with automatic SDK commandline-tools install
and license acceptance.

Behavior summary:
- create a repo-local venv (.venv)
- install buildozer into venv
- patch buildozer to use .buildozer_global inside the workspace
- ensure Android commandline-tools/sdkmanager exists under .buildozer_global/android/platform/android-sdk
  (download and install commandline-tools if missing)
- accept Android SDK licenses and try to install platform-tools, platforms;android-33 and build-tools;36.1.0
- cd to workdir and run buildozer (answers 'y' to root prompt)
- emit artifact path to GITHUB_OUTPUT

This script is intended to be used as the entrypoint of a GitHub Action that runs from the
repository root (after checkout). It is defensive and best-effort to work on ephemeral runners.
"""

import os
import subprocess
import sys
import shutil
import tempfile
from os import environ as env

# will be set by create_and_use_venv()
VENV_DIR = None
VENV_PYTHON = None
VENV_BIN = None


def main():
    repository_root = os.path.abspath(env.get("INPUT_REPOSITORY_ROOT", "."))
    workdir = env.get("INPUT_WORKDIR", ".")

    change_owner(env.get("USER", "runner"), repository_root)
    fix_home()

    create_and_use_venv(repository_root)
    install_buildozer(env.get("INPUT_BUILDOZER_VERSION", "master"))
    apply_buildozer_settings()
    apply_patches()

    # Ensure SDK commandline tools exist and accept licenses before building
    ensure_commandline_tools_and_accept_licenses(repository_root)

    change_directory(repository_root, workdir)
    run_command(env.get("INPUT_COMMAND", "buildozer android debug"))
    set_output(repository_root, workdir)


def change_owner(user, repository_root):
    # No-op placeholder
    return


def fix_home():
    env["HOME"] = env.get("HOME_DIR", env.get("HOME", "/home/runner"))


def create_and_use_venv(repository_root):
    global VENV_DIR, VENV_PYTHON, VENV_BIN
    VENV_DIR = os.path.join(repository_root, ".venv")
    python_creator = sys.executable

    if not os.path.exists(VENV_DIR):
        print(f"Creating virtualenv at {VENV_DIR} ...")
        subprocess.check_call([python_creator, "-m", "venv", VENV_DIR])
    else:
        print(f"Using existing virtualenv at {VENV_DIR} ...")

    VENV_PYTHON = os.path.join(VENV_DIR, "bin", "python")
    VENV_BIN = os.path.join(VENV_DIR, "bin")

    subprocess.check_call([VENV_PYTHON, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"]) 

    env["VIRTUAL_ENV"] = VENV_DIR
    env["PATH"] = VENV_BIN + ":" + env.get("PATH", "")
    print(f"Activated venv: {VENV_PYTHON}")


def install_buildozer(buildozer_version):
    print("::group::Installing Buildozer into venv")
    if not VENV_PYTHON:
        print("::error::Venv not prepared")
        exit(1)

    pip_cmd = [VENV_PYTHON, "-m", "pip", "install", "--upgrade"]

    try:
        if buildozer_version == "stable":
            subprocess.check_call([*pip_cmd, "buildozer"])
        elif os.path.exists(buildozer_version) and os.path.exists(os.path.join(buildozer_version, "buildozer", "__init__.py")):
            subprocess.check_call([*pip_cmd, buildozer_version])
        elif buildozer_version.startswith("git+"):
            subprocess.check_call([*pip_cmd, buildozer_version])
        elif buildozer_version == "":
            print("::warning::Buildozer is not installed because buildozer_version is empty.")
        else:
            subprocess.check_call([*pip_cmd, f"git+https://github.com/kivy/buildozer.git@{buildozer_version}"])
    except subprocess.CalledProcessError as e:
        print("::error::Failed to install buildozer into venv:", e)
        exit(1)
    print("::endgroup::")


def apply_buildozer_settings():
    env["BUILDOZER_WARN_ON_ROOT"] = "1"
    env["APP_ANDROID_ACCEPT_SDK_LICENSE"] = "1"
    env["BUILDOZER_BUILD_DIR"] = "./.buildozer"
    env["BUILDOZER_BIN"] = "./bin"


def ensure_commandline_tools_and_accept_licenses(repository_root):
    """
    Ensure sdkmanager exists under .buildozer_global/android/platform/android-sdk; if not,
    download commandline-tools, install them into that SDK root, accept licenses and install packages.
    """
    buildozer_global = os.path.join(env.get("GITHUB_WORKSPACE", ""), os.path.normpath(env.get("INPUT_REPOSITORY_ROOT", repository_root)), ".buildozer_global")
    sdk_root = os.path.join(buildozer_global, "android", "platform", "android-sdk")
    sdkmanager = os.path.join(sdk_root, "tools", "bin", "sdkmanager")

    # alternative path in newer layouts
    alt_sdkmanager = os.path.join(sdk_root, "cmdline-tools", "latest", "bin", "sdkmanager")
    cmdline_tools_zip_urls = [
        # commonly available commandline-tools tarball (version may change in the future)
        "https://dl.google.com/android/repository/commandlinetools-linux-9477386_latest.zip",
        "https://dl.google.com/android/repository/commandlinetools-linux-8512546_latest.zip",
    ]

    if os.path.exists(sdkmanager) or os.path.exists(alt_sdkmanager):
        if os.path.exists(alt_sdkmanager):
            sdkmanager = alt_sdkmanager
        print(f"sdkmanager found at {sdkmanager}")
    else:
        # try to download commandline tools and install into sdk_root
        print("sdkmanager not found under .buildozer_global — attempting to download commandline-tools")
        try:
            os.makedirs(sdk_root, exist_ok=True)
            tmp = tempfile.mkdtemp()
            zip_path = os.path.join(tmp, "cmdline-tools.zip")
            downloaded = False
            for url in cmdline_tools_zip_urls:
                try:
                    print(f"Downloading commandline-tools from {url} ...")
                    subprocess.check_call(["curl", "-fsSL", "-o", zip_path, url])
                    downloaded = True
                    break
                except subprocess.CalledProcessError:
                    print(f"Failed to download from {url}, trying next URL...")
            if not downloaded:
                print("::warning::Could not download commandline-tools. Skipping automatic sdkmanager install.")
                shutil.rmtree(tmp, ignore_errors=True)
                return

            # unzip into sdk_root/cmdline-tools/latest
            dest = os.path.join(sdk_root, "cmdline-tools")
            os.makedirs(dest, exist_ok=True)
            subprocess.check_call(["unzip", "-q", zip_path, "-d", tmp])
            # the zip contains a folder named 'cmdline-tools'
            # move extracted cmdline-tools to sdk_root/cmdline-tools/latest
            extracted = os.path.join(tmp, "cmdline-tools")
            latest_dest = os.path.join(dest, "latest")
            if os.path.exists(latest_dest):
                shutil.rmtree(latest_dest)
            shutil.move(extracted, latest_dest)
            sdkmanager = os.path.join(latest_dest, "bin", "sdkmanager")
            os.chmod(sdkmanager, 0o755)
            print(f"Installed commandline-tools to {latest_dest}")
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception as e:
            print(f"::warning::Failed to install commandline-tools automatically: {e}")
            return

    # Prepare environment for sdkmanager
    local_env = os.environ.copy()
    local_env["ANDROID_SDK_ROOT"] = sdk_root
    local_env["ANDROID_HOME"] = sdk_root

    # Accept licenses
    try:
        print("Accepting Android SDK licenses (sdkmanager --licenses) ...")
        subprocess.check_call(f"yes | \"{sdkmanager}\" --licenses", shell=True, env=local_env)
        print("Accepted Android SDK licenses.")
    except subprocess.CalledProcessError as e:
        print(f"::warning::Failed to accept licenses with sdkmanager ({e}). Continuing — Buildozer may still prompt.")

    packages = [
        "platform-tools",
        "platforms;android-33",
        "build-tools;36.1.0",
    ]
    try:
        print("Installing Android SDK packages:", packages)
        pkg_cmd = f'"{sdkmanager}" ' + " ".join(f'\"{p}\"' for p in packages)
        subprocess.check_call(pkg_cmd, shell=True, env=local_env)
        print("Installed requested Android SDK packages.")
    except subprocess.CalledProcessError as e:
        print(f"::warning::Failed to install some SDK packages ({e}). Buildozer may still try to install them later.")


def change_directory(repository_root, workdir):
    directory = os.path.join(repository_root, workdir)
    if not os.path.exists(directory):
        print(f"::error::Workdir '{directory}' does not exist.")
        exit(1)
    os.chdir(directory)
    print(f"Changed directory to '{directory}'")


def apply_patches():
    print("::group::Applying patches to Buildozer (venv installation)")
    if not VENV_PYTHON:
        print("::error::Venv python not found.")
        print("::endgroup::")
        return

    try:
        buildozer_file = (
            subprocess.check_output(
                [VENV_PYTHON, "-c", "import buildozer,inspect; print(buildozer.__file__)"],
                stderr=subprocess.STDOUT,
            )
            .decode()
            .strip()
        )
    except subprocess.CalledProcessError:
        print("Buildozer not yet installed in venv — skipping patch step.")
        print("::endgroup::")
        return

    print(f"Found buildozer file at: {buildozer_file}")

    try:
        with open(buildozer_file, "r", encoding="utf-8") as f:
            source = f.read()
    except Exception as e:
        print(f"::error::Cannot read buildozer file: {e}")
        print("::endgroup::")
        return

    new_source = source.replace(
        """
    @property
    def global_buildozer_dir(self):
        return join(expanduser('~'), '.buildozer')
""",
        f"""
    @property
    def global_buildozer_dir(self):
        return '{env.get("GITHUB_WORKSPACE", "")}/{env.get("INPUT_REPOSITORY_ROOT", "")}/.buildozer_global'
""",
    )

    if new_source == source:
        print("::warning::Cannot change global buildozer directory (no match).")
    else:
        with open(buildozer_file, "w", encoding="utf-8") as f:
            f.write(new_source)
        print("Patched buildozer global_buildozer_dir successfully.")

    print("::endgroup::")


def run_command(command):
    print(f"Running command: {command}")
    try:
        subprocess.check_call(f"echo y | {command}", shell=True, env=os.environ)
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
