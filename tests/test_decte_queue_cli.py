from pathlib import Path

from gobshite.cli import build_parser


def test_decte_queue_builder_command_parses_host_paths(tmp_path):
    task_configs=tmp_path/'tasks'
    output=tmp_path/'queue.json'
    args=build_parser().parse_args([
        'decte-queue-build',str(task_configs),str(output)])
    assert args.command=='decte-queue-build'
    assert args.task_config_directory==task_configs
    assert args.output==output
