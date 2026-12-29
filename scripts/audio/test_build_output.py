"""Exercise the asset builder's file handling without decoding or encoding audio."""

from argparse import Namespace
import json
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

import pytest


spec = spec_from_file_location('build_music', Path(__file__).with_name('build-music.py'))
builder = module_from_spec(spec)
spec.loader.exec_module(builder)


@pytest.fixture
def task(tmp_path, monkeypatch):
    args = Namespace(source=tmp_path / 'source', out=tmp_path / 'release')
    args.source.write_bytes(b'first build')

    def fake_build(args, source, stage):
        files = {}
        for name in ('intro.mp3', 'loop.mix.mp3'):
            path = stage / name
            path.write_bytes(source.read_bytes())
            files[name] = {'sha256': builder.sha256(path), 'bytes': path.stat().st_size}
        manifest = {'format': 'audio/mpeg', 'version': 1, 'files': files}
        (stage / 'manifest.json').write_text(json.dumps(manifest))
        return files

    monkeypatch.setattr(builder, 'build', fake_build)
    return args


def test_rebuild_preserves_unrelated_files_and_subdirectories(task):
    notes = task.out / 'notes' / 'review.txt'
    notes.parent.mkdir(parents=True)
    notes.write_text('preserve')
    builder.publish_build(task)
    task.source.write_bytes(b'second build')
    builder.publish_build(task)
    assert (task.out / 'intro.mp3').read_bytes() == b'second build'
    assert notes.read_text() == 'preserve'
    assert not list(task.out.glob('.build-*'))


@pytest.mark.parametrize('prior_build', [True, False])
def test_collision_stops_the_whole_publication(task, prior_build):
    task.out.mkdir()
    if prior_build:
        builder.publish_build(task)
    (task.out / 'loop.mix.mp3').write_bytes(b'mine')
    before = {p.name: p.read_bytes() for p in task.out.iterdir()}
    task.source.write_bytes(b'new build')
    with pytest.raises(ValueError, match='untracked or edited'):
        builder.publish_build(task)
    assert {p.name: p.read_bytes() for p in task.out.iterdir()} == before


def test_failed_build_keeps_previous_outputs(task, monkeypatch):
    builder.publish_build(task)
    before = {p.name: p.read_bytes() for p in task.out.iterdir()}

    def failing_build(args, source, stage):
        (stage / 'intro.mp3').write_bytes(b'partial')
        raise RuntimeError('interrupted')

    monkeypatch.setattr(builder, 'build', failing_build)
    with pytest.raises(RuntimeError, match='interrupted'):
        builder.publish_build(task)
    assert {p.name: p.read_bytes() for p in task.out.iterdir()} == before


def test_refuses_input_collision_and_unknown_manifest(task):
    task.out.mkdir()
    task.source = task.out / 'intro.mp3'
    task.source.write_bytes(b'original')
    with pytest.raises(ValueError, match='Unsafe output'):
        builder.publish_build(task)
    assert task.source.read_bytes() == b'original'
    receipt = task.out / 'manifest.json'
    receipt.write_text('{"another": "tool"}')
    with pytest.raises(ValueError, match='Unrecognized manifest'):
        builder.publish_build(task)
    assert receipt.read_text() == '{"another": "tool"}'


def test_output_symlink_is_not_followed(task):
    task.out.mkdir()
    alias = task.out / 'intro.mp3'
    alias.symlink_to(task.source)
    with pytest.raises(ValueError, match='Unsafe output'):
        builder.publish_build(task)
    assert task.source.read_bytes() == b'first build'
    assert alias.is_symlink()
