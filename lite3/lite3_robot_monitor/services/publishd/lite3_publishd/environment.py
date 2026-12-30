"""Same environment contract as the corresponding bridge."""

from lite3_ros_adapter.environment import command, options


def publisher_command(runtime, config, version):
    return command(runtime, config, version, "publisher"), options(runtime, version)
