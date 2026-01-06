#!/bin/python3
"""
Buildozer action — robust venv + SDK commandline-tools installer

This script is intended to be the entrypoint for a GitHub Action that builds
an Android APK with Buildozer. It creates a repo-local virtualenv, installs
Buildozer inside it, patches Buildozer to use a workspace-local global dir,
ensures Android commandline-tools (sdkmanager) exist under
.buildozer_global/android/platform/android-sdk, accepts licenses, installs
required SDK packages (platform-tools, platforms;android-33, build-tools),
then runs Buildozer from the specified workdir.

This version is defensive and attempts to work on GitHub-hosted runners.
"""

import os
import subprocess
import sys
import shutil
import tempfile
from os import environ as env

# Global values set by create_and_use_venv()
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

    # Ensure SDK commandline-tools exist and accept licenses before building
    ensure_commandline_tools_and_accept_licenses(repository_root)

    change_directory(repository_root, workdir)
    run_command(env.get("INPUT_COMMAND", "buildozer android debug"))
    set_output(repository_root, workdir)


def change_owner(user, repository_root):
    # Placeholder (no-op). Could call chown if required.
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

    # upgrade pip inside venv
    subprocess.check_call([VENV_PYTHON, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"])

    # export to environment so later steps use venv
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
    download Google commandline-tools, install them into that SDK root, accept licenses and install packages.
    This function will try a couple of known download URLs and will create a minimal
    tools/bin shim so Buildozer's expectations (tools/bin/sdkmanager) are met.

    This function uses a workspace-local SDK root:
      <GITHUB_WORKSPACE>/<INPUT_REPOSITORY_ROOT>/.buildozer_global/android/platform/android-sdk
    """
    buildozer_global = os.path.join(env.get("GITHUB_WORKSPACE", ""), os.path.normpath(env.get("INPUT_REPOSITORY_ROOT", repository_root)), ".buildozer_global")
    sdk_root = os.path.join(buildozer_global, "android", "platform", "android-sdk")

    # prefer tools/bin/sdkmanager (legacy location used by some tools)
    legacy_sdkmanager = os.path.join(sdk_root, "tools", "bin", "sdkmanager")
    # newer location under cmdline-tools/<release>/bin/sdkmanager
    cmdline_candidate = os.path.join(sdk_root, "cmdline-tools", "latest", "bin", "sdkmanager")

    # URLs for commandline tools zips (may need updating in future)
    cmdline_urls = [
        "https://dl.google.com/android/repository/commandlinetools-linux-9477386_latest.zip",
        "https://dl.google.com/android/repository/commandlinetools-linux-8512546_latest.zip",
    ]

    sdkmanager_path = None

    if os.path.exists(legacy_sdkmanager):
        sdkmanager_path = legacy_sdkmanager
        print(f"Found sdkmanager at legacy path: {sdkmanager_path}")
    elif os.path.exists(cmdline_candidate):
        sdkmanager_path = cmdline_candidate
        print(f"Found sdkmanager at cmdline-tools path: {sdkmanager_path}")
    else:
        # try to download and install commandline tools into sdk_root
        print("sdkmanager not found — attempting to download and install Android commandline-tools into workspace .buildozer_global")
        try:
            os.makedirs(sdk_root, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix="cmdline-tools-")
            zip_path = os.path.join(tmp, "cmdline-tools.zip")
            downloaded = False
            for url in cmdline_urls:
                try:
                    print(f"Downloading: {url}")
                    subprocess.check_call(["curl", "-fsSL", "-o", zip_path, url])
                    downloaded = True
                    break
                except subprocess.CalledProcessError:
                    print(f"download failed for {url}, trying next")
            if not downloaded:
                print("::warning::Failed to download commandline-tools — sdkmanager will be unavailable.")
                shutil.rmtree(tmp, ignore_errors=True)
                return

            # unzip into tmp and then move cmdline-tools into sdk_root/cmdline-tools/latest
            subprocess.check_call(["unzip", "-q", zip_path, "-d", tmp])
            extracted = os.path.join(tmp, "cmdline-tools")
            if not os.path.exists(extracted):
                # some zips contain a top-level folder, try to find it
                for name in os.listdir(tmp):
                    cand = os.path.join(tmp, name)
                    if os.path.isdir(cand) and "cmdline-tools" in name:
                        extracted = cand
                        break

            dest_parent = os.path.join(sdk_root, "cmdline-tools")
            os.makedirs(dest_parent, exist_ok=True)
            latest_dest = os.path.join(dest_parent, "latest")
            if os.path.exists(latest_dest):
                shutil.rmtree(latest_dest)
            shutil.move(extracted, latest_dest)

            sdkmanager_path = os.path.join(latest_dest, "bin", "sdkmanager")
            os.chmod(sdkmanager_path, 0o755)
            print(f"Installed commandline-tools -> {latest_dest}")

            # create legacy tools/bin shim so Buildozer can find sdkmanager at tools/bin/sdkmanager
            shim_tools_bin = os.path.join(sdk_root, "tools", "bin")
            os.makedirs(shim_tools_bin, exist_ok=True)
            shim_sdkmanager = os.path.join(shim_tools_bin, "sdkmanager")
            if os.path.exists(shim_sdkmanager):
                os.remove(shim_sdkmanager)
            try:
                os.symlink(sdkmanager_path, shim_sdkmanager)
            except Exception:
                # fallback to copying
                shutil.copyfile(sdkmanager_path, shim_sdkmanager)
                os.chmod(shim_sdkmanager, 0o755)

            # cleanup tmp
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception as e:
            print(f"::warning::Failed to install commandline-tools automatically: {e}")
            return

    if not sdkmanager_path or not os.path.exists(sdkmanager_path):
        print("::warning::sdkmanager still not available after install attempt — Buildozer may try to install SDK itself.")
        return

    # Prepare env for sdkmanager and accept licenses
    local_env = os.environ.copy()
    local_env["ANDROID_SDK_ROOT"] = sdk_root
    local_env["ANDROID_HOME"] = sdk_root
    # ensure tool is executable
    try:
        os.chmod(sdkmanager_path, 0o755)
    except Exception:
        pass

    try:
        print("Accepting SDK licenses via sdkmanager --licenses ...")
        subprocess.check_call(f'yes | "{sdkmanager_path}" --sdk_root="{sdk_root}" --licenses', shell=True, env=local_env)
        print("Accepted SDK licenses.")
    except subprocess.CalledProcessError as e:
        print(f"::warning::Failed to accept licenses: {e} — continuing, Buildozer may still prompt")

    # Install packages
    packages = ["platform-tools", "platforms;android-33", "build-tools;36.1.0"]
    try:
        print("Installing SDK packages:", packages)
        pkg_cmd = f'"{sdkmanager_path}" --sdk_root="{sdk_root}" ' + " ".join(f'\"{p}\"' for p in packages)
        subprocess.check_call(pkg_cmd, shell=True, env=local_env)
        print("Installed SDK packages.")
    except subprocess.CalledProcessError as e:
        print(f"::warning::Failed to install SDK packages: {e} — Buildozer might install them later.")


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
