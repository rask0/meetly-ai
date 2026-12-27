"""
Auto-start configuration for Meetly AI on Windows.

Two approaches:
  1. Windows Task Scheduler - trigger on user login (recommended)
  2. Registry Run key - simpler but runs without window station context
"""

import logging
import os
import sys
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

APP_NAME = "MeetlyAI"
TASK_NAME = "MeetlyAI_AutoStart"
PROJECT_ROOT = Path(__file__).parent.parent


def register_task_scheduler():
    """
    Create a Windows Task Scheduler entry that launches Meetly AI
    when the user logs in.
    """
    python_exe = sys.executable
    main_py = str(PROJECT_ROOT / "main.py")

    # Build XML task definition
    xml = _build_task_xml(python_exe, main_py)
    xml_path = PROJECT_ROOT / "meetly_task.xml"

    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(xml)

    try:
        result = subprocess.run(
            ["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip())
        logger.info(f"Task Scheduler task '{TASK_NAME}' created successfully.")
    finally:
        if xml_path.exists():
            xml_path.unlink()


def unregister_task_scheduler():
    """Remove the auto-start task from Task Scheduler."""
    result = subprocess.run(
        ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
        capture_output=True, text=True
    )
    if result.returncode == 0:
        logger.info(f"Task '{TASK_NAME}' removed.")
    else:
        logger.warning(f"Could not remove task: {result.stderr.strip()}")


def register_registry_run():
    """
    Simpler alternative: add Meetly AI to HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.
    This runs the app for the current user at every login.
    """
    import winreg  # type: ignore  # Windows only

    python_exe = sys.executable
    main_py = str(PROJECT_ROOT / "main.py")
    cmd = f'"{python_exe}" "{main_py}"'

    key = winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Run",
        0,
        winreg.KEY_SET_VALUE,
    )
    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
    winreg.CloseKey(key)
    logger.info(f"Registry Run key set: {cmd}")


def unregister_registry_run():
    """Remove the registry Run entry."""
    import winreg  # type: ignore

    key = winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Run",
        0,
        winreg.KEY_SET_VALUE,
    )
    try:
        winreg.DeleteValue(key, APP_NAME)
        logger.info("Registry Run key removed.")
    except FileNotFoundError:
        logger.warning("Registry Run key not found.")
    finally:
        winreg.CloseKey(key)


# ------------------------------------------------------------------
# Task XML template
# ------------------------------------------------------------------

def _build_task_xml(python_exe: str, main_py: str) -> str:
    import getpass
    username = getpass.getuser()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Meetly AI - Automatic meeting transcription for Microsoft Teams</Description>
    <Author>{username}</Author>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{username}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{python_exe}</Command>
      <Arguments>"{main_py}"</Arguments>
      <WorkingDirectory>{Path(main_py).parent}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
