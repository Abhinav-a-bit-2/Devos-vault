import base64
import json

from devos.adapters import Registry
from devos.adapters.pypi import declared_repository, pypi_name
from devos.capture import classify
from devos.core import DevosError
from devos.services import IngestService
from devos.watches import refresh_input
from tests.helpers import FakeTransport, VaultCase, commits, repo, response

OPENCV_PYTHON = {"info": {
    "name": "opencv-python", "version": "5.1.0.95", "summary": "Wrapper package for OpenCV python bindings.",
    "home_page": "https://github.com/opencv/opencv-python", "license": "Apache 2.0", "requires_python": ">=3.7",
    "project_urls": {"Homepage": "https://github.com/opencv/opencv-python"},
    "requires_dist": ['numpy>=2; python_version >= "3.9"', "numpy<2.0; python_version < '3.9'",
                      'pytest; extra == "test"'],
    "description": ("# OpenCV on Wheels\nPre-built CPU-only OpenCV packages for Python.\n"
                    "Source: https://github.com/opencv/opencv-python\n"
                    "Built from https://github.com/opencv/opencv/releases and licensed as "
                    "https://github.com/opencv/opencv/blob/master/LICENSE\n"
                    "Support the project: https://github.com/sponsors/opencv\n")}}


def github(full_name, ident, text="Open Source Computer Vision Library"):
    base = f"https://api.github.com/repos/{full_name.lower()}"
    readme = {"path": "README.md", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
    return {base: response(repo(full_name=full_name, id=ident)), base + "/readme": response(readme),
            base + "/commits?sha=main&per_page=1": response(commits())}


class PyPIParsingTests(VaultCase):
    def test_names_urls_and_selection(self):
        self.assertEqual(pypi_name("https://pypi.org/project/OpenCV_Python/"), "opencv-python")
        self.assertEqual(pypi_name("https://pypi.org/project/opencv-python/4.10.0.84/"), "opencv-python")
        self.assertEqual(pypi_name("pypi:Requests"), "requests")
        for value in ("https://pypi.org/search/?q=cv", "https://pypi.org/simple/numpy/", "https://evil.test/project/x/"):
            with self.assertRaises(DevosError):
                pypi_name(value)
        registry = Registry()
        self.assertEqual(registry.select("https://pypi.org/project/opencv-python/").descriptor.key, "pypi")
        self.assertEqual(registry.select("pypi:numpy").descriptor.key, "pypi")
        self.assertEqual(registry.select("opencv/opencv").descriptor.key, "github")
        page = classify("https://pypi.org/project/opencv-python/")
        self.assertEqual((page["type"], page["input"]), ("package", "pypi:opencv-python"))
        self.assertEqual(classify("https://pypi.org/search/?q=cv")["type"], "web_page")
        self.assertEqual(refresh_input("pypi", "opencv-python/metadata"), "pypi:opencv-python")

    def test_only_a_declared_source_repository_counts(self):
        self.assertEqual(declared_repository({"project_urls": {"Source": "https://github.com/psf/requests",
                                                               "Documentation": "https://requests.readthedocs.io"}}),
                         ("psf/requests", "Source"))
        # Issue trackers and docs do not name the code; a non-GitHub homepage is not a repository.
        self.assertEqual(declared_repository({"home_page": "https://numpy.org", "project_urls": {
            "tracker": "https://github.com/numpy/numpy/issues"}}), (None, None))
        # Two different repositories under source labels: not ours to pick.
        self.assertEqual(declared_repository({"project_urls": {"Source": "https://github.com/a/one",
                                                               "Repository": "https://github.com/b/two"}}), (None, None))
        self.assertEqual(declared_repository({"project_urls": {"Source": "https://github.com/sponsors/a"}}), (None, None))


class PyPIImportTests(VaultCase):
    def test_wrapper_package_links_its_repository_and_mentions_the_upstream_project(self):
        routes = {"https://pypi.org/pypi/opencv-python/json": response(OPENCV_PYTHON), **github("opencv/opencv", 7)}
        service = IngestService(self.store, transport=FakeTransport(routes))
        job = service.ingest(["opencv/opencv", "https://pypi.org/project/opencv-python/"])
        self.assertEqual(job["state"], "complete", job)
        upstream, package = (target["result"]["entity_id"] for target in job["targets"])
        self.assertEqual(self.store.entity(package)["type_key"], "package")
        edges = {(row["relation_key"], row["name"]) for row in self.store.all(
            "SELECT e.relation_key,v.name FROM edges e JOIN entity_views v ON v.entity_id=e.object_id "
            "WHERE e.subject_id=?", (package,))}
        self.assertIn(("source_repository", "opencv/opencv-python"), edges)
        self.assertIn(("depends_on", "numpy"), edges)
        self.assertNotIn(("depends_on", "pytest"), edges)  # extras are not runtime dependencies
        self.assertFalse(any(name.startswith("sponsors/") for _, name in edges))
        # The upstream project is the repository already in the vault, linked by what the page says.
        mention = self.store.one("SELECT object_id FROM edges WHERE subject_id=? AND relation_key='mentions'", (package,))
        self.assertEqual(self.store.canonical_id(mention["object_id"]), upstream)
        self.assertEqual(self.count("edges", f"subject_id='{package}' AND relation_key='source_repository' "
                                             f"AND object_id='{upstream}'"), 0)  # a wrapper is not the upstream
        graph = self.vault.graph(root=package)
        self.assertIn(upstream, {node["id"] for node in graph["nodes"]})

    def test_a_dependency_stub_becomes_the_imported_package(self):
        routes = github("example/vectorkit", 101)
        routes["https://api.github.com/repos/example/vectorkit/contents/requirements.txt"] = response(
            {"path": "requirements.txt", "encoding": "base64",
             "content": base64.b64encode(b"opencv_python>=4\n").decode()})
        routes["https://pypi.org/pypi/opencv-python/json"] = response(OPENCV_PYTHON)
        service = IngestService(self.store, transport=FakeTransport(routes))
        self.assertEqual(service.ingest(["example/vectorkit"])["state"], "complete")
        stub = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='pypi' AND normalized_value='opencv-python'")
        job = service.ingest(["pypi:opencv-python"])
        self.assertEqual(job["state"], "complete", job)
        self.assertEqual(job["targets"][0]["result"]["entity_id"], stub["entity_id"])
        self.assertFalse(job["targets"][0]["result"]["review_required"])

    def test_malformed_metadata_fails_the_target(self):
        routes = {"https://pypi.org/pypi/broken/json": response(["nope"])}
        job = IngestService(self.store, transport=FakeTransport(routes)).ingest(["pypi:broken"])
        self.assertNotEqual(job["state"], "complete")
        self.assertEqual(self.count("entities", "type_key='package'"), 0)


class PyPICaptureTests(VaultCase):
    def test_saving_a_pypi_page_imports_the_package_even_if_saved_before_as_a_web_page(self):
        from devos.capture import CaptureService
        from devos.projects import ProjectService

        project = ProjectService(self.store).create("Vision")["id"]
        captures = CaptureService(self.store)
        with self.store.transaction():  # how the page was saved before PyPI was a source
            old = self.vault._new_entity("web_page")
            self.store.execute("INSERT INTO identifiers VALUES (?,?,?,?,?,?)",
                               ("old-url", old, "url", "https://pypi.org/project/opencv-python/", "alias", "2026-12-01"))
        result = captures.save("https://pypi.org/project/opencv-python/", title="opencv-python · PyPI", project=project)
        self.assertEqual((result["outcome"], result["type"], result["kind"]), ("importing", "package", "PyPI package"))
        routes = {"https://pypi.org/pypi/opencv-python/json": response(OPENCV_PYTHON)}
        job = IngestService(self.store, transport=FakeTransport(routes)).resume(result["job_id"])
        self.assertEqual(job["state"], "complete", job)
        self.assertFalse(job["targets"][0]["result"]["review_required"])
        self.assertEqual(self.count("review_items"), 0)
        check = captures.check("https://pypi.org/project/opencv-python/")
        self.assertTrue(check["saved"])
        self.assertEqual([p["id"] for p in check["projects"]], [project])
