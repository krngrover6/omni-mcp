"""ROS checks never probe real processes, secrets or the network in tests."""
import json
import tempfile
from omniverse_scene_mcp import ros2_check as ros


def test_ros_environment_without_installation_does_not_spawn_commands():
    calls = []
    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError('Unexpected process')
    with tempfile.TemporaryDirectory() as folder:
        report = ros.environment_check(env={}, which=lambda name: None, runner=refuse,
                                       workspace=folder, isaac_root=folder, user_config=folder + '/missing.json')
        assert isinstance(report, dict)
        json.dumps(report, allow_nan=False)
    assert not calls


def test_ros_scrubs_secrets_and_blocks_non_allowlisted_cli_commands():
    secret = 'not-a-real-credential-12345'
    result = ros.scrub({'message': secret}, env={'PRIVATE_TOKEN': secret})
    assert secret not in json.dumps(result)
    called = []
    try:
        ros.run_ros2_cli('ros2', ['topic', 'pub'], runner=lambda *a, **kw: called.append(a))
    except ValueError:
        pass
    else:
        raise AssertionError('Publishing must be refused before spawning a process')
    assert not called
    assert isinstance(ros.setup_plan(), dict)


def test_ros_linux_install_facts_from_setup_ros_env_sh():
    import os
    from pathlib import Path
    if os.name == "nt":
        return  # the Linux launcher facts only apply on Linux
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "setup_ros_env.sh").write_text(
            'DEFAULT_ROS_DISTRO="jazzy"\nif [[ "$UBUNTU_VERSION" == "22.04" ]]; then\n    DEFAULT_ROS_DISTRO="humble"\n'
            'elif [[ "$UBUNTU_VERSION" == "24.04" ]]; then\n    DEFAULT_ROS_DISTRO="jazzy"\nfi\n'
            'export RMW_IMPLEMENTATION="rmw_fastrtps_cpp"\n')
        lib = root / "exts" / "isaacsim.ros2.core" / "jazzy" / "lib"
        lib.mkdir(parents=True)
        (lib / "librmw_fastrtps_cpp.so").write_text("")
        (root / "apps").mkdir()
        (root / "apps" / "isaacsim.exp.full.kit").write_text(
            '[settings."filter:platform"."windows-x86_64"]\nisaac.startup.ros_bridge_extension = ""\n'
            '[settings."filter:platform"."linux-x86_64"]\nisaac.startup.ros_bridge_extension = "isaacsim.ros2.bridge"\n')
        install = ros._install_check(root)
        assert install["setup_ros_env"]["file"] == "setup_ros_env.sh"
        assert install["setup_ros_env"]["distro_by_ubuntu"] == {"22.04": "humble", "24.04": "jazzy"}
        assert install["setup_ros_env"]["default_rmw"] == "rmw_fastrtps_cpp"
        assert install["bundled_rmw"] == {"jazzy": ["rmw_fastrtps_cpp"]}
        kit = ros._scan_kit_files(root)[0]
        assert kit["enables_bridge_on_linux"] and not kit["enables_bridge_on_windows"] and kit["enables_bridge_here"]
        report = ros.environment_check(env={}, which=lambda name: None, workspace=folder, isaac_root=folder,
                                       user_config=folder + "/missing.json", ros_opt_root=folder + "/no_opt_ros")
        assert report["ready"]["bridge_enabled_at_startup"] and report["platform"] == "linux-x86_64"
        assert "ros-" in next(n["how"] for n in report["needs"] if n["code"] == "ros_cli_missing")
        # installed from apt but not sourced: say 'source', not 'install'
        opt = root / "opt_ros" / "jazzy"
        opt.mkdir(parents=True)
        (opt / "setup.bash").write_text("")
        report = ros.environment_check(env={}, which=lambda name: None, workspace=folder, isaac_root=folder,
                                       user_config=folder + "/missing.json", ros_opt_root=root / "opt_ros")
        codes = [n["code"] for n in report["needs"]]
        assert "ros_not_sourced" in codes and "ros_cli_missing" not in codes
        assert report["ros_installed_in_opt"] == ["jazzy"] and "source /opt/ros/jazzy" in report["story"]
    assert ros.scrub({"x": "ubuntu"}, env={"DESKTOP_SESSION": "ubuntu"}) == {"x": "ubuntu"}
