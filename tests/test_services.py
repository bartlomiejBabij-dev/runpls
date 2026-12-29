import json
import unittest

from runpls.checks.services import CHECK, DATABASES_CHECK, Compose, _read_compose
from runpls.machine import Machine, Output
from runpls.model import Result
from runpls.repo import Repo
from tests.helpers import FAIL, OK, WARN, FakeMachine, Files, RepoTestCase

COMPOSE = {"compose.yaml": "services: {}"}
SERVER = "docker version --format {{.Server.Version}}"
DOWN = Output(1, "", "failed to connect to the docker API at unix:///var/run/docker.sock")
DENIED = Output(1, "", "permission denied while trying to connect to the docker API")


class ServicesTestCase(RepoTestCase):
    def services(
        self,
        files: Files,
        model: "dict | Output | None" = None,
        ports: "dict[int, str] | None" = None,
        published: str = "",
        networks: str = "bridge\n",
        **answers: Output,
    ) -> dict[str, Result]:
        """Check `files` with a running Docker, for which Compose resolves to `model`."""
        root = self.folder(files)
        config = model if isinstance(model, Output) else Output(0, json.dumps(model or {}), "")
        label = f"label=com.docker.compose.project.working_dir={root}"
        machine = FakeMachine(
            {"docker": "Docker version 29.1.0"},
            ports=ports,
            answers={
                SERVER: Output(0, "29.1.0\n", ""),
                f"docker compose -f {root / 'compose.yaml'} config --format json": config,
                f"docker ps --filter {label} --format {{{{.Ports}}}}": Output(0, published, ""),
                "docker network ls --format {{.Name}}": Output(0, networks, ""),
                "docker volume ls --format {{.Name}}": Output(0, "", ""),
                **answers,
            },
        )
        checks = (CHECK, DATABASES_CHECK)
        results = (result for check in checks for result in check.run(Repo(root), machine))
        return {result.name: result for result in results}


class DockerTest(ServicesTestCase):
    def test_not_installed(self) -> None:
        docker = self.run_check(CHECK, COMPOSE)["docker"]
        fix = "install Docker from https://docs.docker.com/get-docker/"
        self.assertResult(docker, FAIL, "not installed", fix)

    def test_is_only_one_way_to_run_a_project_with_code(self) -> None:
        self.assertIs(self.run_check(CHECK, {**COMPOSE, "go.mod": ""})["docker"].status, WARN)

    def test_podman_will_do(self) -> None:
        machine = FakeMachine({"podman": "podman version 5.0.0"})
        self.assertResult(self.run_check(CHECK, COMPOSE, machine)["docker"], OK, "Podman 5.0.0")

    def test_not_running(self) -> None:
        for os_name, extra, answer, fix in (
            ("linux", {}, DOWN, "sudo systemctl start docker"),
            ("linux", {}, DENIED, "sudo usermod -aG docker $USER && newgrp docker"),
            ("macos", {}, DOWN, "open -a Docker"),
            ("macos", {"colima": "0.6"}, DOWN, "colima start"),
            ("windows", {}, DOWN, "start Docker Desktop"),
        ):
            with self.subTest(fix):
                tools = {"docker": "Docker version 29.1.0", **extra}
                machine = FakeMachine(tools, answers={SERVER: answer}, os_name=os_name)
                docker = self.run_check(CHECK, COMPOSE, machine)["docker"]
                self.assertResult(docker, FAIL, "installed, but", fix)


DATABASE = {"services": {"db": {"ports": [{"published": "5432", "protocol": "tcp"}]}}}


class ComposeTest(ServicesTestCase):
    def test_free_port(self) -> None:
        port = self.services(COMPOSE, DATABASE)["port"]
        self.assertResult(port, OK, "5432 is available to Compose")

    def test_taken_port(self) -> None:
        results = self.services(COMPOSE, DATABASE, {5432: "postgres (pid 812)"})
        message = "taken by postgres (pid 812), but Compose service db wants it"
        self.assertResult(results["port 5432"], FAIL, message)

    def test_port_taken_by_the_project_itself(self) -> None:
        results = self.services(
            COMPOSE, DATABASE, {5432: "docker"}, published="0.0.0.0:5432->5432/tcp"
        )
        self.assertNotIn("port 5432", results)

    def test_external_network(self) -> None:
        model = {"networks": {"proxy": {"name": "traefik", "external": True}}}
        result = self.services(COMPOSE, model)["compose.yaml"]
        self.assertResult(result, FAIL, "traefik does not exist", "docker network create traefik")
        self.assertNotIn("compose.yaml", self.services(COMPOSE, model, networks="traefik\n"))

    def test_variables_without_a_value(self) -> None:
        warning = 'level=warning msg="The \\"API_KEY\\" variable is not set. Defaulting to blank."'
        result = self.services(COMPOSE, Output(0, "{}", warning))["compose.yaml"]
        self.assertResult(result, WARN, "uses API_KEY without a value")

    def test_errors_are_passed_on(self) -> None:
        error = "required variable PASSWORD is missing a value: set it in .env"
        result = self.services(COMPOSE, Output(1, "", error))["compose.yaml"]
        self.assertResult(result, FAIL, error, "docker compose -f compose.yaml config")

    def test_missing_env_file(self) -> None:
        root = self.folder(COMPOSE)
        error = Output(1, "", f"env file {root}/.env.docker not found: stat …")
        machine = FakeMachine(
            {"docker": "Docker version 29.1.0"},
            answers={f"docker compose -f {root / 'compose.yaml'} config --format json": error},
        )
        for files, expected in (
            ({}, ["docker", "compose.yaml"]),
            ({".env.docker.example": ""}, ["docker"]),
        ):
            self.write(root, files)
            names = [result.name for result in CHECK.run(Repo(root), machine)]
            self.assertEqual(names, expected, "a template next to it is reported as such")

    def test_log_lines_are_not_the_error(self) -> None:
        output = Output(1, "", 'time="now" level=warning msg="x"\nservices.web is invalid\n')
        result = self.services(COMPOSE, output)["compose.yaml"]
        self.assertEqual(result.message, "services.web is invalid")

    def test_files_included_from_the_network_are_left_alone(self) -> None:
        error = 'git remote resource is disabled by "COMPOSE_EXPERIMENTAL_GIT_REMOTE"'
        self.assertNotIn("compose.yaml", self.services(COMPOSE, Output(1, "", error)))


@unittest.skipIf(Machine().run("docker", "compose", "version").code, "needs Docker Compose")
class RealComposeTest(RepoTestCase):
    """Compose resolves files without a running Docker, so this works in many places."""

    def test_understands_the_real_thing(self) -> None:
        root = self.folder(
            {
                "compose.yaml": """
                    x-image: &image { image: "postgres:${PG_VERSION}" }
                    services:
                      db: { <<: *image, ports: ["127.0.0.1:${DB_PORT:-5499}:5432", "53:53/udp"] }
                      debug: { <<: *image, ports: ["5498:1"], profiles: [debug] }
                    networks: { proxy: { external: true } }
                """
            }
        )
        compose = _read_compose(Repo(root), Machine(), "compose.yaml")
        self.assertEqual(compose.error, "")
        self.assertEqual(compose.ports, {5499: "db"})
        self.assertEqual(compose.unset, ["PG_VERSION"])

    def test_never_fetches_anything(self) -> None:
        for url in ("https://github.com/docker/awesome-compose.git", "oci://docker.io/library/x"):
            with self.subTest(url):
                files = {
                    "compose.yaml": "include: [nested.yaml]\nservices: {}",
                    "nested.yaml": f"include: ['{url}']",
                }
                compose = _read_compose(Repo(self.folder(files)), Machine(), "compose.yaml")
                self.assertEqual(compose, Compose("compose.yaml"))


class DatabaseTest(ServicesTestCase):
    def test_nothing_answers(self) -> None:
        for url, name, port in (
            ("postgres://me:secret@localhost/app", "PostgreSQL", 5432),
            ("postgresql+asyncpg://me:secret@127.0.0.1:5433/app", "PostgreSQL", 5433),
            ("mysql2://root@localhost:3306/app?x=1", "MySQL", 3306),
            ("redis://localhost:6379/0", "Redis", 6379),
            ("mongodb://localhost/app", "MongoDB", 27017),
            ("jdbc:postgresql://localhost:5432/app", "PostgreSQL", 5432),
        ):
            with self.subTest(url):
                files = {".env": f"DATABASE_URL={url}\n"}
                result = self.run_check(DATABASES_CHECK, files)[name]
                fix = f"start {name} on port {port}"
                self.assertResult(result, FAIL, f"nothing answers on localhost:{port}", fix)
                self.assertTrue(result.setup)
                self.assertEqual(result.source, "DATABASE_URL in .env")
                self.assertNotIn("secret", repr(result))
                running = self.run_check(DATABASES_CHECK, files, FakeMachine(ports={port: ""}))[
                    name
                ]
                self.assertResult(running, OK, "answers on")

    def test_databases_elsewhere_are_not_probed(self) -> None:
        for url in ("postgres://db:5432/app", "postgres://db.example.com/app", "https://localhost"):
            with self.subTest(url):
                self.assertEqual(self.run_check(DATABASES_CHECK, {".env": f"URL={url}\n"}), {})

    def test_compose_can_start_it(self) -> None:
        files = {**COMPOSE, ".env": "DATABASE_URL=postgres://localhost/app\n"}
        database = self.services(files, DATABASE)["PostgreSQL"]
        self.assertResult(database, FAIL, fix="docker compose up -d db")


class CommandsTest(RepoTestCase):
    def test_compose_up_is_for_projects_without_code(self) -> None:
        machine = FakeMachine()
        alone = Repo(self.folder({"deploy/docker-compose.yml": ""}))
        self.assertEqual(
            list(CHECK.start(alone, machine)), ["docker compose -f deploy/docker-compose.yml up"]
        )
        with_code = Repo(self.folder({**COMPOSE, "go.mod": ""}))
        self.assertEqual(list(CHECK.start(with_code, machine)), [])


if __name__ == "__main__":
    unittest.main()
