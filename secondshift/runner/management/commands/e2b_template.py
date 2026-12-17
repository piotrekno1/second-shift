"""Build the E2B template this runner's sandboxes start from."""

import djclick as click
from django.conf import settings

from secondshift.runner.backends.e2b import E2BHosts, build_template
from secondshift.runner.services import enabled_images, support_images


@click.command()
def command() -> None:
    """Build the template, with Docker and every image the runner uses.

    A session's sandbox can't pull images, so build it again after changing
    the sandbox images, CPUs or memory, or upgrading SecondShift.
    """
    if not settings.RUNNER_E2B_API_KEY:
        raise click.ClickException("Set SECONDSHIFT_RUNNER_E2B_API_KEY first.")
    images = list(dict.fromkeys([*enabled_images(), *support_images(E2BHosts())]))
    for image in images:
        click.echo(f"Adding {image}")
    build_template(
        settings.RUNNER_E2B_API_KEY, settings.RUNNER_E2B_TEMPLATE, images, click.echo
    )
    click.echo(f"Built the E2B template {settings.RUNNER_E2B_TEMPLATE}.")
