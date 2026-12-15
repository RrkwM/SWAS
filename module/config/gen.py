"""Generate only SWAS metadata. IndexGenerator.generate() would also stage files."""

from alasio.config.entry.mod_entry import ModEntry
from alasio.config_dev.gen_index import IndexGenerator
from alasio.ext.env import set_project_root
from alasio.logger import logger


def generate():
    set_project_root(__file__, up=3)
    logger.mute(fd=True)
    entry = ModEntry.create(__file__, uppath=3)
    # Pinned API. Keep the deploy policy independent of upstream defaults.
    IndexGenerator(entry)._generate(gitadd=None)


if __name__ == "__main__":
    generate()
