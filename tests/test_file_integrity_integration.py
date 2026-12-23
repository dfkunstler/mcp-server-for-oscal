"""
Integration tests for file integrity checking with server startup behavior.

This module tests the integration between file integrity checking and server startup,
ensuring that the server properly validates package integrity during initialization
and exits with appropriate status codes when integrity failures occur.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from tests.test_file_integrity_utils import (
    TestPackageManager,
    create_sample_oscal_files,
)


class TestFileIntegrityIntegration:
    """Integration test cases for file integrity checking with server startup."""

    @pytest.fixture(autouse=True)
    def skip_store_init(self):
        """These tests cover startup integrity handling, not store initialization.

        main() runs with a mocked config, whose oscal_store_db_path would be a
        MagicMock. Store wiring is covered by TestStartupStoreWiring in tests/test_main.py.
        """
        with patch("mcp_server_for_oscal.main._init_oscal_store"):
            yield

    def setup_method(self):
        """Set up test fixtures for each test method."""
        self.test_manager = TestPackageManager()
        self.test_manager.__enter__()

    def teardown_method(self):
        """Clean up test fixtures after each test method."""
        self.test_manager.__exit__(None, None, None)

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("sys.argv", ["main.py"])
    def test_successful_server_startup_with_valid_packages(
        self, mock_logging_config, mock_config, mock_mcp, mock_verify_integrity
    ):
        """Test successful server startup when bundled content passes integrity check.

        Requirements: 8.1, 8.2, 8.6
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"
        mock_verify_integrity.return_value = None  # Success (no exception)

        # Import and run main
        from mcp_server_for_oscal.main import PACKAGE_DIR, main

        # Execute test
        main()

        # Verify bundled content was checked once, against the package directory
        mock_verify_integrity.assert_called_once_with(PACKAGE_DIR)

        # Verify transport validation was called
        mock_config.validate_transport.assert_called_once()

        # Verify MCP server was started (integrity checks passed)
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("mcp_server_for_oscal.main.logger")
    @patch("sys.argv", ["main.py"])
    def test_server_exit_with_status_code_2_on_integrity_failure(
        self,
        mock_logger,
        mock_logging_config,
        mock_config,
        mock_mcp,
        mock_verify_integrity,
    ):
        """Test server exits with status code 2 when integrity verification fails.

        Requirements: 6.3, 6.5
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"

        # Make integrity verification fail
        mock_verify_integrity.side_effect = RuntimeError("File schema1.json has been modified")

        # Import main function
        from mcp_server_for_oscal.main import main

        # Execute test and verify SystemExit with code 2 is raised
        with pytest.raises(SystemExit) as exc_info:
            main()

        assert exc_info.value.code == 2

        # Verify integrity verification was attempted
        mock_verify_integrity.assert_called()

        # Verify error was logged before exit
        mock_logger.exception.assert_called_once()
        error_call_args = mock_logger.exception.call_args[0][0]
        assert "failed integrity verification" in error_call_args

        # Verify MCP server was NOT started (integrity check failed)
        mock_mcp.run.assert_not_called()

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("mcp_server_for_oscal.main.logger")
    @patch("sys.argv", ["main.py"])
    def test_logging_of_integrity_failures_before_server_exit(
        self,
        mock_logger,
        mock_logging_config,
        mock_config,
        mock_mcp,
        mock_verify_integrity,
    ):
        """Test that integrity failures are logged with details before server exit.

        Requirements: 6.5
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"

        # Make integrity verification fail with specific error
        integrity_error = RuntimeError("File catalog.json missing from package.")
        mock_verify_integrity.side_effect = integrity_error

        # Import main function
        from mcp_server_for_oscal.main import main

        # Execute test and verify SystemExit with code 2 is raised
        with pytest.raises(SystemExit) as exc_info:
            main()

        assert exc_info.value.code == 2

        # Verify detailed error (package dir and the failing file) was logged before exit
        from mcp_server_for_oscal.main import PACKAGE_DIR

        mock_logger.exception.assert_called_once()
        log_args = mock_logger.exception.call_args[0]
        rendered = log_args[0] % log_args[1:]
        assert str(PACKAGE_DIR) in rendered
        assert "catalog.json" in rendered

        # Verify MCP server was NOT started
        mock_mcp.run.assert_not_called()

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("sys.argv", ["main.py"])
    def test_verification_of_oscal_schemas_directory_only(
        self, mock_logging_config, mock_config, mock_mcp, mock_verify_integrity
    ):
        """Test that the bundled content directories are verified at startup.

        Requirements: 8.1, 8.2, 8.6
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"
        mock_verify_integrity.return_value = None  # Success

        # Import main function
        from mcp_server_for_oscal.main import PACKAGE_DIR, main
        from mcp_server_for_oscal.tools.utils import BUNDLED_CONTENT_DIRS

        # Execute test
        main()

        # One call covering every bundled content dir under the package directory
        mock_verify_integrity.assert_called_once_with(PACKAGE_DIR)
        assert BUNDLED_CONTENT_DIRS == (
            "oscal_schemas",
            "oscal_metaschema",
            "oscal_specifications",
            "oscal_datatypes",
            "oscal_findings",
        )

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("sys.argv", ["main.py"])
    def test_oscal_schemas_failure_causes_exit_code_2(
        self, mock_logging_config, mock_config, mock_mcp, mock_verify_integrity
    ):
        """Test that failure in oscal_schemas integrity check causes exit code 2.

        Requirements: 8.1, 8.3
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"

        # Make integrity check fail
        mock_verify_integrity.side_effect = RuntimeError("oscal_schemas integrity failure")

        # Import main function
        from mcp_server_for_oscal.main import main

        # Execute test and verify SystemExit with code 2 is raised
        with pytest.raises(SystemExit) as exc_info:
            main()

        assert exc_info.value.code == 2

        # Verify integrity was checked once
        assert mock_verify_integrity.call_count == 1

        # Verify MCP server was NOT started
        mock_mcp.run.assert_not_called()

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("mcp_server_for_oscal.main.logger")
    @patch("sys.argv", ["main.py"])
    def test_integrity_check_path_resolution_for_oscal_schemas(
        self,
        mock_logger,
        mock_logging_config,
        mock_config,
        mock_mcp,
        mock_verify_integrity,
    ):
        """Test that integrity check uses the package directory next to main.py.

        Requirements: 8.1, 8.6
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"
        mock_verify_integrity.return_value = None  # Success

        # Import main function
        import mcp_server_for_oscal.main as main_module

        # Execute test
        main_module.main()

        assert mock_verify_integrity.call_count == 1
        call_arg = mock_verify_integrity.call_args_list[0][0][0]

        # Verify path is resolved relative to main.py location
        assert isinstance(call_arg, Path), f"Expected Path object, got {type(call_arg)}"
        assert call_arg.is_absolute(), f"Path should be absolute: {call_arg}"
        assert call_arg == Path(main_module.__file__).parent
        assert (call_arg / "oscal_schemas").is_dir()

    @patch("mcp_server_for_oscal.main.verify_bundled_content")
    @patch("mcp_server_for_oscal.main.mcp")
    @patch("mcp_server_for_oscal.main.config")
    @patch("mcp_server_for_oscal.main.logging.basicConfig")
    @patch("mcp_server_for_oscal.main.logger")
    @patch("sys.argv", ["main.py"])
    def test_server_continues_after_successful_integrity_checks(
        self,
        mock_logger,
        mock_logging_config,
        mock_config,
        mock_mcp,
        mock_verify_integrity,
    ):
        """Test that server continues normal initialization after successful integrity checks.

        Requirements: 8.1, 8.6
        """
        # Setup mocks
        mock_config.aws_profile = "default"
        mock_config.log_level = "INFO"
        mock_config.transport = "stdio"
        mock_verify_integrity.return_value = None  # Success

        # Import main function
        from mcp_server_for_oscal.main import main

        # Execute test
        main()

        # Verify integrity check completed successfully
        assert mock_verify_integrity.call_count == 1

        # Verify transport validation was called (part of normal initialization)
        mock_config.validate_transport.assert_called_once()

        # Verify server startup logging occurred
        mock_logger.info.assert_called()
        info_calls = [call[0] for call in mock_logger.info.call_args_list]
        startup_logged = any("Starting MCP Server" in str(call) for call in info_calls)
        assert startup_logged, "Server startup should be logged"

        # Verify MCP server was started (normal initialization continued)
        mock_mcp.run.assert_called_once_with(transport="stdio")

    def test_integration_with_real_verify_function_valid_package(self):
        """Test integration with real verify_package_integrity function using valid package.

        This test uses the actual verify_package_integrity function with a real test package
        to ensure integration works correctly.

        Requirements: 6.1, 6.2, 6.4
        """
        # Create a valid test package
        test_files = create_sample_oscal_files()
        package_dir = self.test_manager.create_test_package("valid_integration_test", test_files)

        # Import the real function
        from mcp_server_for_oscal.tools.utils import verify_package_integrity

        # Verify that the function works with our test package
        try:
            verify_package_integrity(package_dir)
        except Exception as e:
            pytest.fail(f"verify_package_integrity should pass for valid package, but got: {e}")

    def test_integration_with_real_verify_function_tampered_package(self):
        """Test integration with real verify_package_integrity function using tampered package.

        This test uses the actual verify_package_integrity function with a tampered test package
        to ensure integration detects integrity failures correctly.

        Requirements: 6.3, 6.5
        """
        # Create a test package and tamper with it
        test_files = create_sample_oscal_files()
        package_dir = self.test_manager.create_test_package("tampered_integration_test", test_files)

        # Tamper with one of the files
        self.test_manager.tamper_file(package_dir, "catalog.json", "append")

        # Import the real function
        from mcp_server_for_oscal.tools.utils import verify_package_integrity

        # Verify that the function detects the tampering
        with pytest.raises(RuntimeError) as exc_info:
            verify_package_integrity(package_dir)

        error_message = str(exc_info.value)
        assert "catalog.json has been modified" in error_message
        assert "expected hash" in error_message


class TestFindingsBundleStartup:
    """The published findings (#65) are verified at startup like every other bundle, and must
    have been computed from the NIST files that are bundled."""

    @pytest.fixture
    def package_dir(self, tmp_path: Path) -> Path:
        import shutil

        import mcp_server_for_oscal.main as main_module
        from mcp_server_for_oscal.tools.utils import BUNDLED_CONTENT_DIRS

        pkg = tmp_path / "pkg"
        for name in BUNDLED_CONTENT_DIRS:
            shutil.copytree(Path(main_module.__file__).parent / name, pkg / name)
        return pkg

    @staticmethod
    def _start(package_dir: Path) -> None:
        import mcp_server_for_oscal.main as main_module

        with (
            patch.object(main_module, "PACKAGE_DIR", package_dir),
            patch.object(main_module, "mcp") as mock_mcp,
            patch.object(main_module, "config") as mock_config,
            patch("mcp_server_for_oscal.main.logging.basicConfig"),
            patch("mcp_server_for_oscal.main._init_oscal_store"),
            patch("mcp_server_for_oscal.main._warm_metaschema_index"),
            patch("sys.argv", ["main.py"]),
        ):
            mock_config.log_level = "INFO"
            mock_config.transport = "stdio"
            main_module.main()
            mock_mcp.run.assert_called_once()

    def test_copy_of_the_bundled_content_starts(self, package_dir: Path) -> None:
        self._start(package_dir)

    def test_tampered_findings_file_exits_2(self, package_dir: Path) -> None:
        findings = package_dir / "oscal_findings" / "findings.json"
        findings.write_bytes(findings.read_bytes().replace(b'"findings"', b'"findingz"', 1))
        with pytest.raises(SystemExit) as exc_info:
            self._start(package_dir)
        assert exc_info.value.code == 2

    def test_missing_findings_file_exits_2(self, package_dir: Path) -> None:
        (package_dir / "oscal_findings" / "findings.json").unlink()
        with pytest.raises(SystemExit) as exc_info:
            self._start(package_dir)
        assert exc_info.value.code == 2

    def test_digest_of_a_nist_file_that_differs_from_the_recorded_one_exits_2(
        self, package_dir: Path
    ) -> None:
        """A valid, re-hashed findings file computed from other NIST files is refused."""
        import json

        from mcp_server_for_oscal.tools.utils import write_manifest

        directory = package_dir / "oscal_findings"
        document = json.loads((directory / "findings.json").read_text(encoding="utf-8"))
        name = next(iter(document["nist-files"]))
        document["nist-files"][name] = "0" * 64
        (directory / "findings.json").write_text(json.dumps(document, indent=1), encoding="utf-8")
        # Keep the bundle's own manifest honest, so only the digest check can fail.
        import hashlib

        write_manifest(
            directory,
            {
                "commit": "",
                "file_hashes": {
                    p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(directory.iterdir())
                    if p.name != "hashes.json"
                },
            },
        )
        with pytest.raises(SystemExit) as exc_info:
            self._start(package_dir)
        assert exc_info.value.code == 2
