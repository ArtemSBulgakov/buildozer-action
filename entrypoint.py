#!/bin/python3
"""
Buildozer action — venv-safe version with automatic SDK license acceptance.

Creates a virtualenv inside the repository, installs Buildozer into it,
patches the Buildozer installation (global_buildozer_dir), accepts Android SDK
licenses and installs required build-tools/platforms (if sdkmanager exists),
cd's to workdir, runs buildozer (answering 'y' to root prompts) and emits the
output filename.
"""

import os
import subprocess
import sys
from os import environ as env

# will be set by create_and_use_venv()
VENV_DIR = None
VENV_PYTHON = None
VENV_BIN = None


def main():
    repository_root = os.path.abspath(env["INPUT_REPOSITORY_ROOT"])
    workdir = env["INPUT_WORKDIR"]

    change_owner(env.get("USER", "runner"), repository_root)
    fix_home()

    # create and use virtualenv to avoid PEP 668 issues
    create_and_use_venv(repository_root)

    # install buildozer into venv (and its deps)
    install_buildozer(env["INPUT_BUILDOZER_VERSION"])

    apply_buildozer_settings()

    # apply patches to the buildozer installation located in the venv
    apply_patches()

    # Accept Android SDK licenses and install build-tools/platforms if possible
    accept_android_licenses_and_install()

    # make sure we run in the project workdir
    change_directory(repository_root, workdir)

    # run buildozer using the venv (PATH was already updated)
    run_command(env["INPUT_COMMAND"])

    set_output(repository_root, workdir)


def change_owner(user, repository_root):
    # Placeholder (no-op). Could add chown logic if necessary.
    return


def fix_home():
    # Ensure HOME points somewhere reasonable
    env["HOME"] = env.get("HOME_DIR", env.get("HOME", "/home/runner"))


def create_and_use_venv(repository_root):
    """
    Create a repo-local virtualenv at <repository_root>/.venv (if not exists),
    and update env so subsequent installs/run use it.
    """
    global VENV_DIR, VENV_PYTHON, VENV_BIN
    VENV_DIR = os.path.join(repository_root, ".venv")
    python_creator = sys.executable  # system python used to create venv

    if not os.path.exists(VENV_DIR):
        print(f"Creating virtualenv at {VENV_DIR} ...")
        subprocess.check_call([python_creator, "-m", "venv", VENV_DIR])
    else:
        print(f"Using existing virtualenv at {VENV_DIR} ...")

    VENV_PYTHON = os.path.join(VENV_DIR, "bin", "python")
    VENV_BIN = os.path.join(VENV_DIR, "bin")

    # upgrade pip inside venv
    subprocess.check_call([VENV_PYTHON, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"])

    # export to environment so later steps use venv
    env["VIRTUAL_ENV"] = VENV_DIR
    env["PATH"] = VENV_BIN + ":" + env.get("PATH", "")
    print(f"Activated venv: {VENV_PYTHON}")


def install_buildozer(buildozer_version):
    """
    Install buildozer into the venv (using the venv python).
    """
    print("::group::Installing Buildozer into venv")
    if not VENV_PYTHON:
        print("::error::Venv not prepared")
        exit(1)

    pip_cmd = [VENV_PYTHON, "-m", "pip", "install", "--upgrade"]

    if buildozer_version == "stable":
        subprocess.check_call([*pip_cmd, "buildozer"])
    elif os.path.exists(buildozer_version) and os.path.exists(os.path.join(buildozer_version, "buildozer", "__init__.py")):
        subprocess.check_call([*pip_cmd, buildozer_version])
    elif buildozer_version.startswith("git+"):
        subprocess.check_call([*pip_cmd, buildozer_version])
    elif buildozer_version == "":
        print("::warning::Buildozer is not installed because buildozer_version is empty.")
    else:
        # install from github ref
        subprocess.check_call([*pip_cmd, f"git+https://github.com/kivy/buildozer.git@{buildozer_version}"])
    print("::endgroup::")


def apply_buildozer_settings():
    # Disable interactive root prompt and accept Android SDK license
    env["BUILDOZER_WARN_ON_ROOT"] = "1"
    env["APP_ANDROID_ACCEPT_SDK_LICENSE"] = "1"
    env["BUILDOZER_BUILD_DIR"] = "./.buildozer"
    env["BUILDOZER_BIN"] = "./bin"


def accept_android_licenses_and_install():
    """
    If sdkmanager is available under the buildozer global SDK path, accept
    licenses and try to install required packages (platform-tools, platform, build-tools).
    This function is best-effort: if sdkmanager isn't present yet, it will warn and continue.
    """
    buildozer_global = os.path.join(env.get("GITHUB_WORKSPACE", ""), env.get("INPUT_REPOSITORY_ROOT", ""), ".buildozer_global")
    sdk_root = os.path.join(buildozer_global, "android", "platform", "android-sdk")
    sdkmanager = os.path.join(sdk_root, "tools", "bin", "sdkmanager")

    if not os.path.exists(sdk_root):
        # If sdk root doesn't exist yet, there is nothing to accept/install here.
        print(f"::warning::SDK root not found at {sdk_root}. Skipping license acceptance/install step.")
        return

    if not os.path.exists(sdkmanager):
        # Newer SDK commandline-tools layout may place sdkmanager in 'cmdline-tools'; try alternate path
        alt_sdkmanager = os.path.join(sdk_root, "cmdline-tools", "bin", "sdkmanager")
        if os.path.exists(alt_sdkmanager):
            sdkmanager = alt_sdkmanager
        else:
            print(f"::warning::sdkmanager not found under {sdk_root}. Skipping license acceptance/install step.")
            return

    # Prepare env for sdkmanager
    local_env = os.environ.copy()
    local_env["ANDROID_SDK_ROOT"] = sdk_root
    local_env["ANDROID_HOME"] = sdk_root
    # Ensure sdkmanager is executable
    try:
        os.chmod(sdkmanager, 0o755)
    except Exception:
        pass

    # Accept licenses
    try:
        print("Accepting Android SDK licenses (sdkmanager --licenses) ...")
        subprocess.check_call(f'yes | "{sdkmanager}" --licenses', shell=True, env=local_env)
        print("Accepted Android SDK licenses.")
    except subprocess.CalledProcessError as e:
        print(f"::warning::Failed to accept licenses with sdkmanager ({e}). Continuing — Buildozer may still prompt.")
        # don't exit; continue to attempt to install packages

    # Install required packages (best-effort)
    packages = [
        "platform-tools",
        "platforms;android-33",
        "build-tools;36.1.0",
    ]
    try:
        print("Installing Android SDK packages:", packages)
        pkg_cmd = f'"{sdkmanager}" ' + " ".join(f'"{p}"' for p in packages)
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
    """
    Apply the global_buildozer_dir patch to the buildozer package
    installed inside the venv. We locate the file by asking the venv python.
    """
    print("::group::Applying patches to Buildozer (venv installation)")
    if not VENV_PYTHON:
        print("::error::Venv python not found.")
        print("::endgroup::")
        return

    # ask venv python where buildozer is installed (if present)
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
        # ensure we use the venv buildozer binary by having VENV_BIN in PATH
        # answer 'y' to potential root prompt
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
