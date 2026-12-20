import shlex
import time
import unittest

from audit_support import round_event
from test_dispatch_gate import DispatchGateCase
from test_gate import GateTestCase

SPELLINGS = (
    "gh -R o/r pr create --fill", "gh --repo o/r pr create --fill", "gh --repo=o/r pr create", "gh -Ro/r pr create", "gh pr -R o/r create --fill",
    "gh -R o/r pr --repo o/r create", "gh pr new --fill", "gh -R o/r pr new", "/usr/bin/gh -R o/r pr create", "env gh -R o/r pr create",
    "gh >out pr create",
)
API_DENIED = (
    "gh api -X POST repos/o/r/pulls -f title=t -f head=b -f base=main", "gh api repos/o/r/pulls -f title=t", "gh api --method=POST /repos/o/r/pulls",
    "gh api -XPOST repos/{owner}/{repo}/pulls", "gh api repos/o/r/pulls --input body.json", "gh api -X POST https://api.github.com/repos/o/r/pulls/",
    "gh -R o/r api -X POST repos/o/r/pulls", "gh api -X POST $ENDPOINT -f title=t",
    "gh api graphql -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'", "gh api graphql --input query.json",
    "gh api graphql -F query=@query.graphql", 'gh api graphql -f query="$QUERY"', "gh api -X POST repos/o/r/PULLS -f title=t",
    "gh api -X POST 'repos/o/r/pulls#x' -f title=t",
    # M16: the endpoint spelled with a trailing slash, a query or another case is the GraphQL endpoint too
    "gh api graphql/ -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'",
    "gh api GraphQL -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'",
    "gh api 'graphql?x=1' -f query='mutation { createPullRequest(input: {}) { clientMutationId } }'",
    "gh api /graphql/ --input query.json",
)
# Owner decision (#1219): only the review and review-comment endpoints take a non-GET call; every other `pulls` path is denied.
REVIEW_PATHS = (
    "repos/o/r/pulls/12/reviews", "repos/o/r/pulls/12/reviews/345", "repos/o/r/pulls/12/reviews/345/events", "repos/o/r/pulls/12/reviews/345/dismissals",
    "repos/o/r/pulls/12/reviews/345/comments", "repos/o/r/pulls/12/comments", "repos/o/r/pulls/12/comments/6/replies", "repos/o/r/pulls/comments/6",
    "/repos/o/r/pulls/12/reviews/345", "repos/o/r/pulls/12/reviews/345?x=1",
    # CLAUDE.md section 8 step 4 merges the base into a PR branch with this call; it cannot open or reopen a pull request (owner, #1219)
    "repos/o/r/pulls/12/update-branch",
)
REVIEW_METHODS = ("-X PUT", "-X PATCH", "-X POST", "-X DELETE")
OTHER_PULLS_DENIED = (
    "repos/o/r/pulls", "repos/o/r/pulls/12/merge", "repos/o/r/pulls/12/update-branch/x", "repos/o/r/pulls/12/requested_reviewers",
    "repos/o/r/pulls/12/files", "repos/o/r/pulls/12/reviews/345/other", "repos/o/r/pulls/12/reviews/x", "repos/o/r/pulls/x/reviews", "repos/o/r/pulls/comments",
    "repos/o/r/pulls/12/comments/6", "repos/o/r/pulls/12/reviews/345/", "repos/o/r/pulls/12/reviews/345/events/9", "repos/o/r/pulls/12/%2Freviews",
    "repos/o/r/pulls/12/reviews/345/../../../12", "repos/../r/pulls/12/reviews", "repos/o/../pulls/12/reviews", "repos/o/r/pulls/12/reviews/$ID",
    "repos/o/r/pulls/12/reviews/`id`", "repos/o/r/pulls/12/reviews%2f345", "https://api.github.com/repos/o/r/pulls/12/reviews/345",
    # an encoded slash next to the pulls word is a slash for the server (#1219: "an encoded slash stays denied")
    "repos/o/r/pulls%2F12/reviews", "repos/o/r/pulls%2f12/reviews/345", "repos/o/r/pulls%2F", "repos/o/r%2Fpulls/12/reviews", "repos/o/r%2fpulls",
)
OVERRIDE_DENIED = (
    "gh api -H 'X-HTTP-Method-Override: POST' repos/o/r/pulls", "gh api -H 'X-HTTP-Method-Override: PUT' repos/o/r/pulls/12/reviews/345",
    "gh api -H 'x-http-method-override: POST' repos/o/r/pulls -f title=t",
    "gh api --method GET -H 'X-HTTP-Method-Override: POST' repos/o/r/pulls", "gh api --header 'X-HTTP-Method-Override: POST' repos/o/r/pulls",
    "gh api --header='X-HTTP-Method-Override: POST' repos/o/r/pulls", "gh api -H'X-HTTP-Method-Override: POST' repos/o/r/pulls",
    "gh api -H 'X-Http-Method-Override:POST' repos/o/r/issues", "gh api repos/o/r/issues -H 'X-HTTP-METHOD-OVERRIDE: PATCH'",
    "gh -R o/r api -H 'X-HTTP-Method-Override: POST' repos/o/r/pulls", "gh api -H \"$HEADER\" repos/o/r/pulls", "gh api -H \"X-HTTP-Method-$NAME: POST\" repos/o/r/issues",
)
OVERRIDE_ALLOWED = (
    "gh api -H 'Accept: application/vnd.github+json' repos/o/r/pulls", "gh api --header 'Authorization: Bearer '$TOKEN user",
    "gh api -H 'Accept: application/json' repos/o/r/issues --jq '.[].title'",
)
API_ALLOWED = (
    "gh api repos/o/r/pulls", "gh api repos/o/r/pulls/5", "gh api -X GET repos/o/r/pulls -f state=open", "gh api -X POST repos/o/r/issues -f title=t",
    "gh api -X POST repos/o/r/pulls/5/comments -f body=b", "gh api graphql -f query='{ viewer { login } }'", "gh api user --jq .login",
    "bash -c 'gh api user'", "echo gh api", "git commit -m 'about gh api'", "grep 'gh api' notes.md", "gh api repos/o/r/issues --jq '.[] | .title'",
)
ALIAS_DENIED = (
    "gh alias set pc 'pr create'", "gh alias set pc 'pr new --fill'", "gh alias set pc 'pr -R o/r create'", "gh alias set pc '-R o/r pr create'", "gh alias set pc '--repo=o/r pr new'","gh alias set pc -- '-R o/r pr create'",
    "gh alias set --shell pc 'gh pr create'", "gh alias set -s pc '!gh -R o/r pr create'", "gh alias set --clobber pc 'pr create'", "gh alias set pc -",
    'gh alias set pc "$EXPANSION"',
    # M8: an expansion that is a `gh api` call to pulls or GraphQL, or that lacks the endpoint (the alias call appends it), or that has an override header
    "gh alias set pc 'api -X POST repos/o/r/pulls -f title=t'", "gh alias set pc 'api repos/o/r/pulls'", "gh alias set pc 'api graphql'",
    "gh alias set pc 'api -X POST'", "gh alias set pc 'api'", "gh alias set pc '-R o/r api repos/o/r/pulls'", "gh alias set pc -- 'api repos/o/r/pulls'",
    "gh alias set pc 'api -H \"X-HTTP-Method-Override: POST\" repos/o/r/issues'", "gh alias set pc 'api repos/o/r/pulls; pr view'",
    "gh alias set pc 'api \"repos/o/r/pulls'",
    # #1219: an alias call may append to the endpoint, so even a review path in an expansion is denied
    "gh alias set pc 'api -X PUT repos/o/r/pulls/12/reviews/345'", "gh alias set pc 'api repos/o/r/pulls/comments/6'",
    # #1238: the same for the body edit endpoint
    "gh alias set pc 'api -X PATCH repos/o/r/pulls/12 -f body=text'",
)
# #1238 (owner decision "Allow body/title only"): a PATCH of the exact pull request endpoint passes when every field is `body` or `title`.
BODY_EDIT_ALLOWED = (
    "gh api -X PATCH repos/o/r/pulls/12 -F body=@pr-body.md", "gh api -X PATCH repos/o/r/pulls/12 -f title=x",
    "gh api -X PATCH repos/o/r/pulls/12 -F body=@pr-body.md -f title=x", "gh api --method PATCH repos/o/r/pulls/12 --field body=@f",
    "gh api --method=PATCH repos/o/r/pulls/12 --raw-field title=x", "gh api -XPATCH repos/o/r/pulls/12 -fbody=text", "gh api -X patch repos/o/r/pulls/12 -f body=t",
    "gh api repos/o/r/pulls/12 -X PATCH -F body=@f", "gh api -X PATCH /repos/o/r/pulls/12 -f body=t", "gh api -X PATCH repos/o/r/pulls/12 --field=title=x",
    "gh api -X PATCH repos/o/r/pulls/12 -F body=@f -F body=@g", "gh api -X PATCH repos/o/r/pulls/12 -Fbody=@f",
    "gh api -X PATCH repos/o/r/pulls/12 --raw-field=title=x", "gh api -X=PATCH repos/o/r/pulls/12 -f body=t", "gh api -X POST -X PATCH repos/o/r/pulls/12 -f body=t",
)
BODY_EDIT_DENIED = (
    "gh api -X PATCH repos/o/r/pulls/12 -f state=open", "gh api -X PATCH repos/o/r/pulls/12 -f body=t -f state=open", "gh api -X PATCH repos/o/r/pulls/12 -f base=main",
    "gh api -X PATCH repos/o/r/pulls/12 -f maintainer_can_modify=true -f title=x", "gh api -X PATCH repos/o/r/pulls/12 -f body=t -F base=main",
    "gh api -X PATCH repos/o/r/pulls/12 -f $KEY=open", "gh api -X PATCH repos/o/r/pulls/12 -f \"$KEY=open\"", "gh api -X PATCH repos/o/r/pulls/12 -f `key`=open",
    "gh api -X PATCH repos/o/r/pulls/12 -f body", "gh api -X PATCH repos/o/r/pulls/12 -f =x", "gh api -X PATCH repos/o/r/pulls/12 -f Body=x",
    "gh api -X PATCH repos/o/r/pulls/12", "gh api -X PATCH repos/o/r/pulls/12 --input body.json", "gh api -X PATCH repos/o/r/pulls/12 -f body=t --input body.json",
    "gh api -X POST repos/o/r/pulls/12 -f body=t", "gh api -X PUT repos/o/r/pulls/12 -f body=t", "gh api -X DELETE repos/o/r/pulls/12 -f body=t",
    "gh api repos/o/r/pulls/12 -f body=t", "gh api -X PATCH repos/o/r/pulls/12?state=open -f body=t", "gh api -X PATCH repos/o/r/pulls/12/ -f body=t",
    "gh api -X PATCH repos/o/r/pulls/x -f body=t", "gh api -X PATCH repos/o/r/pulls%2F12 -f body=t", "gh api -X PATCH repos/o/r/pulls/12%2Fx -f body=t",
    "gh api -X PATCH repos/o/r/pulls -f body=t", "gh api -X PATCH repos/o/r/pulls/12/merge -f body=t", "gh api -X PATCH repos/o/r/pulls/12/files -f body=t",
    "gh api -X PATCH repos/../r/pulls/12 -f body=t", "gh api -X PATCH repos/o/r/pulls/$N -f body=t",
    "gh api -X PATCH https://api.github.com/repos/o/r/pulls/12 -f body=t",
    "gh api -X PATCH repos/o/r/pulls/12#x -f body=t", "gh api -X PATCH -X POST repos/o/r/pulls/12 -f body=t",
    # the value must be a literal or `@file` (#1238, item 1): a `$` or a backtick in the value, or in the `@file` path, is denied
    "gh api -X PATCH repos/o/r/pulls/12 -f body=$X", "gh api -X PATCH repos/o/r/pulls/12 -f 'body=$(cat f)'", "gh api -X PATCH repos/o/r/pulls/12 -f title=`id`",
    "gh api -X PATCH repos/o/r/pulls/12 -F body=@$FILE", "gh api -X PATCH repos/o/r/pulls/12 -F 'body=@`ls`'", "gh api -X PATCH repos/o/r/pulls/12 -f body='a $X b'",
    # a bundled short flag (here -i with -f) is a cluster that the gate cannot read, so it fails closed
    "gh api -X PATCH repos/o/r/pulls/12 -f body=t -if state=open", "gh api -X PATCH repos/o/r/pulls/12 -iF state=open",
)
ALIAS_ALLOWED = ("gh alias set pv 'pr view'", "gh alias set --shell pv '!gh pr list | head'", "gh alias list", "gh alias set --help",
                 "gh alias set me 'api user --jq .login'", "gh alias set iss 'api repos/o/r/issues -H \"Accept: application/json\"'")
ALIAS_IMPORT_DENIED = ("gh alias import aliases.yml", "gh alias import -", "gh alias import --clobber aliases.yml", "gh -R o/r alias import f", "gh alias --help import f")


class GithubOriginCase(GateTestCase):
    """A repo whose origin is a GitHub URL (pushes still go to the local bare repo): the gate allows -R only for that repository."""

    def github_origin(self, slug="Org/Repo"):
        self.git("remote", "set-url", "origin", f"https://github.com/{slug}.git")
        self.git("remote", "set-url", "--push", "origin", self.origin)

    def audited_github_branch(self, slug="Org/Repo"):
        """A pushed branch with a passing record for the GitHub origin URL. The base is configured: the fixture URL is not a reachable remote."""
        self.github_origin(slug)
        self.start_branch("feature", "feat: a")
        self.write_ledger("feature", [round_event()], url=f"https://github.com/{slug}.git")
        self.git("config", "branch.feature.gh-merge-base", "main")
        self.assertEqual(self.record().returncode, 0)


class PrSpellingTest(GithubOriginCase):
    def test_every_spelling_is_denied_without_a_record(self):
        self.github_origin("o/r")
        self.start_branch("feature", "feat: a")
        for command in SPELLINGS:
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "no record")

    def test_every_spelling_is_denied_as_a_wrapped_form(self):
        for command in SPELLINGS:
            with self.subTest(command=command):
                self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run gh pr create as a plain command")

    def test_every_spelling_is_denied_in_a_substitution(self):
        self.start_branch("feature", "feat: a")
        for command in SPELLINGS:
            for wrapped in (f"echo $({command})", f"echo `{command}`"):
                with self.subTest(command=wrapped):
                    self.assertIsNotNone(self.denial(self.gate(wrapped)))

    def test_every_spelling_is_denied_when_the_command_cannot_be_parsed(self):
        for command in SPELLINGS:
            with self.subTest(command=command):
                self.assert_denied(self.gate(f'{command} "open'), "no branch to check: the command cannot be parsed")

    def test_every_spelling_is_allowed_with_a_passing_record(self):
        self.audited_github_branch("o/r")
        for command in SPELLINGS:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))

    def test_the_options_after_the_command_words_are_still_read(self):
        self.audited_github_branch("o/r")
        self.assert_denied(self.gate("gh -R o/r pr create --base other"), "base mismatch")
        self.assert_denied(self.gate("gh pr -R o/r create --head nowhere"), "push first")

    def test_a_redirection_in_front_is_no_help_only_command(self):
        # The old gate denied these (an unchecked form); the help exemption must not allow them.
        self.start_branch("feature", "feat: a")
        for command in ("2>/dev/null gh pr create --help", ">out gh pr create -h", "gh >out pr create --help", "/usr/bin/gh 2>/dev/null pr new -h"):
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "no record")

    def test_a_command_that_is_no_pr_create_is_allowed(self):
        for command in ("gh -R o/r pr list", "gh pr -R o/r view 1", "gh -R o/r pr create --help", "gh pr new -h", "gh pr status", "gh -R o/r issue create"):
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))


class OtherRepositoryTest(GithubOriginCase):
    """The gate allows -R only for a target that it proves is the origin repository; every other target is denied with a reason that says so."""

    def test_a_passing_record_does_not_allow_another_repository(self):
        self.audited_github_branch()
        self.assert_allowed(self.gate("gh pr create"))
        for command in ("gh pr create -R org/other", "gh -R org/other pr create", "gh pr create --repo=org/other --head feature",
                        "gh pr create -R https://github.com/org/other.git", "gh pr create -R github.com/org/other",
                        "gh pr create -R GitHub.com/org/other.git"):
            with self.subTest(command=command):
                reason = self.assert_denied(self.gate(command), "other repository")
                self.assertIn("org/other", reason)

    def test_a_passing_record_allows_the_working_directory_repository_in_every_form(self):
        self.audited_github_branch()
        for target in ("Org/Repo", "org/repo", "ORG/REPO", "org/repo.git", "Org/Repo.git", "github.com/org/repo", "GitHub.com/Org/Repo.git",
                       "https://github.com/org/repo", "https://github.com/Org/Repo.git/", "git@github.com:org/repo.git", "ssh://git@github.com/ORG/REPO"):
            with self.subTest(target=target):
                self.assert_allowed(self.gate(f"gh pr create -R {target}"))
        for command in ("gh pr create -R org/repo -R Org/Repo.git", "gh pr create --repo org/repo --repo=org/repo --body -Rorg/repo"):
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))

    def test_a_passing_record_denies_a_target_that_cannot_be_matched(self):
        self.audited_github_branch()
        for command in ("gh pr create -R $REPO", "gh pr create -R other", "gh pr create -R https://example.com/org/repo", "gh pr create -R org/..",
                        "gh pr create -R org/repo/extra", "gh pr create -R", "gh pr create -R ''", "gh pr create -R ghe.example.com/org/repo",
                        "gh pr create -dR org/other", "gh pr create -fRorg/other", "gh pr create -dR org/repo",
                        "gh pr create -R org/repo -dR org/other"):  # a short flag cluster that reaches R: pflag reads its value, the gate does not
            with self.subTest(command=command):
                self.assertIn("cannot be matched", self.assert_denied(self.gate(command), "other repository"))

    def test_a_passing_record_denies_an_option_value_that_looks_like_the_repository_option(self):
        # Every -R/--repo word must match the origin: one of them can be the value of another option, and then the real one is hidden.
        self.audited_github_branch()
        for command in ("gh pr create -R org/other --body -Rorg/repo", "gh pr create -R org/other --title --repo=org/repo",
                        "gh pr create -R org/repo --body -Rorg/other"):
            with self.subTest(command=command):
                self.assertIn("org/other", self.assert_denied(self.gate(command), "other repository"))

    def test_an_origin_that_cannot_be_read_denies_a_target(self):
        self.start_branch("feature", "feat: a")  # the fixture origin is a local path: it has no owner/repo pair
        self.assertIn("cannot be matched", self.assert_denied(self.gate("gh pr create -R org/other"), "other repository"))
        self.git("remote", "remove", "origin")
        self.assertIn("cannot be matched", self.assert_denied(self.gate("gh pr create -R org/other"), "other repository"))

    def test_another_repository_is_named_in_every_option_form(self):
        self.github_origin()
        self.start_branch("feature", "feat: a")
        for option in ("-R org/other", "--repo org/other", "--repo=org/other", "-Rorg/other", "-R https://github.com/org/other.git"):
            for command in (f"gh {option} pr create", f"gh pr {option} create", f"gh pr create {option} --base main"):
                with self.subTest(command=command):
                    reason = self.assert_denied(self.gate(command), "other repository")
                    self.assertIn("org/other", reason)
                    self.assertNotIn("no record", reason)

    def test_another_repository_is_named_instead_of_a_missing_branch(self):
        self.github_origin()
        reason = self.assert_denied(self.gate("gh pr create -R org/other --head nowhere"), "other repository")
        self.assertIn("org/other", reason)

    def test_the_working_directory_repository_gives_the_usual_reason(self):
        self.github_origin()
        self.start_branch("feature", "feat: a")
        for target in ("Org/Repo", "org/repo", "ORG/REPO", "org/repo.git", "https://github.com/org/repo", "https://github.com/Org/Repo.git/", "git@github.com:org/repo.git"):
            with self.subTest(target=target):
                self.assert_denied(self.gate(f"gh pr create -R {target}"), "no record")
        self.assert_denied(self.gate("gh pr create -R org/repo --head nowhere"), "push first")


class ApiTest(GateTestCase):
    def test_a_call_that_opens_a_pull_request_is_denied(self):
        for command in API_DENIED:
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "gh api that opens a pull request is denied")

    def test_a_call_that_opens_a_pull_request_is_denied_when_wrapped(self):
        for command in API_DENIED:
            with self.subTest(command=command):
                self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run gh api pulls as a plain command")

    def test_a_read_only_call_with_a_shell_variable_gets_the_way_to_write_it_readably(self):
        for command in ("bash -c 'for n in 1 2 3; do gh api repos/o/r/issues/$n --jq .title; done'", 'gh api repos/o/r/issues/$n "open'):
            with self.subTest(command=command):
                reason = self.denial(self.gate(command))
                self.assertIsNotNone(reason)
                self.assertIn("one plain command with literal arguments (no `$`, backtick, loop or pipe before it)", reason)
                self.assertIn("a read-only GET in that form is allowed", reason)

    def test_a_write_to_a_review_path_is_allowed(self):
        # The method does not change the decision, so the two field forms rotate over the paths. "" is no -X: the fields imply a POST.
        fields = ("-F body=@review.md", "-f body=text")
        for index, path in enumerate(REVIEW_PATHS):
            for method in (*REVIEW_METHODS, ""):
                command = f"gh api {method} {path} {fields[(index + len(method)) % 2]}".replace("  ", " ")
                with self.subTest(command=command):
                    self.assert_allowed(self.gate(command))

    def test_a_write_to_another_pulls_path_is_denied(self):
        for index, path in enumerate(OTHER_PULLS_DENIED):
            command = f"gh api {REVIEW_METHODS[index % len(REVIEW_METHODS)]} {path} -f body=text"
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "gh api that opens a pull request is denied")

    def test_a_patch_of_a_pull_request_with_only_a_body_or_title_field_is_allowed(self):
        for command in BODY_EDIT_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))

    def test_a_body_edit_is_denied_with_a_method_override_header(self):
        command = "gh api -X PATCH -H 'X-HTTP-Method-Override: POST' repos/o/r/pulls/12 -f body=text"
        self.assert_denied(self.gate(command), "gh api with a method-override header is denied")

    def test_a_body_edit_is_denied_when_wrapped(self):
        command = "gh api -X PATCH repos/o/r/pulls/12 -f body=text"
        self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run gh api pulls as a plain command")

    def test_a_write_to_a_review_path_is_denied_with_a_method_override_header(self):
        command = "gh api -X PUT -H 'X-HTTP-Method-Override: POST' repos/o/r/pulls/12/reviews/345 -f body=text"
        self.assert_denied(self.gate(command), "gh api with a method-override header is denied")

    def test_a_write_to_a_review_path_is_denied_when_wrapped(self):
        command = "gh api -X PUT repos/o/r/pulls/12/reviews/345 -f body=text"
        self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run gh api pulls as a plain command")

    def test_a_graphql_call_that_reads_its_query_from_a_file_is_still_denied(self):
        self.assert_denied(self.gate("gh api graphql -F query=@update.graphql -f id=ID"), "gh api that opens a pull request is denied")

    def test_a_read_only_call_and_another_write_are_allowed(self):
        for command in API_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))


def _body_edit_denied_test(command):
    def test(self):
        reason = self.denial(self.gate(command))
        self.assertIsNotNone(reason)
        self.assertIn("gh api", reason)
    return test


# #1238: "Each deny case of item 2 is denied, one test per case." One test method per command of BODY_EDIT_DENIED.
for _index, _command in enumerate(BODY_EDIT_DENIED):
    setattr(ApiTest, f"test_a_body_edit_deny_case_{_index:02d}_is_denied", _body_edit_denied_test(_command))


class ApiOverrideTest(GateTestCase):
    def test_a_call_with_a_method_override_header_is_denied(self):
        for command in OVERRIDE_DENIED:
            with self.subTest(command=command):
                self.assertIn("gh api", self.denial(self.gate(command)) or "")

    def test_a_call_with_the_header_only_is_denied_with_the_override_reason(self):
        for command in OVERRIDE_DENIED:
            if "pulls" not in command:
                with self.subTest(command=command):
                    self.assert_denied(self.gate(command), "gh api with a method-override header is denied")
        self.assert_denied(self.gate(OVERRIDE_DENIED[0]), "gh api with a method-override header is denied")

    def test_a_call_with_the_header_is_denied_when_wrapped(self):
        for command in OVERRIDE_DENIED:
            with self.subTest(command=command):
                reason = self.denial(self.gate(f"bash -c {shlex.quote(command)}"))
                self.assertIsNotNone(reason)
                self.assertTrue(reason.startswith("unchecked command form: run gh api "), reason)

    def test_a_call_with_the_header_is_denied_in_a_substitution(self):
        for command in OVERRIDE_DENIED:
            for wrapped in (f"echo $({command})", f"echo `{command}`"):
                with self.subTest(command=wrapped):
                    self.assertIsNotNone(self.denial(self.gate(wrapped)))

    def test_a_call_with_the_header_is_denied_when_the_command_cannot_be_parsed(self):
        self.assert_denied(self.gate(f'{OVERRIDE_DENIED[2]} "open'), "unchecked command form: the command cannot be parsed")

    def test_another_header_is_allowed(self):
        for command in OVERRIDE_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))


class ApiSpeedTest(GateTestCase):
    def test_many_calls_in_one_command_are_gated_in_linear_time(self):
        started = time.monotonic()
        reason = self.denial(self.gate("gh api user " * 3000))  # denied: a call with 300 characters that cannot be read
        self.assertLess(time.monotonic() - started, 10)
        self.assertIsNotNone(reason)

    def test_a_separator_character_inside_a_quote_does_not_hide_the_endpoint(self):
        for command in ("bash -c 'gh api -X POST -f t=\"a|b\" repos/o/r/pulls'", "bash -c 'gh api -f t=\"a;b\" -X POST repos/o/r/pulls'",
                        "gh api -X POST -f t='a;b' repos/o/r/pulls \"open"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.denial(self.gate(command)))

    def test_a_long_call_that_cannot_be_read_is_denied_when_wrapped(self):
        self.assert_denied(self.gate(f"bash -c 'gh api user --jq {'x' * 400}'"), "unchecked command form: run gh api pulls as a plain command")


class AliasTest(GateTestCase):
    def test_an_alias_that_runs_a_pull_request_create_is_denied(self):
        for command in ALIAS_DENIED:
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "gh alias set with an expansion that opens a pull request")

    def test_an_alias_set_is_denied_when_wrapped(self):
        for command in ALIAS_DENIED + ALIAS_ALLOWED[:1]:  # the expansions with the PR words get the PR reason first
            with self.subTest(command=command):
                self.assertIsNotNone(self.denial(self.gate(f"bash -c {shlex.quote(command)}")))
        self.assert_denied(self.gate(f"bash -c {shlex.quote(ALIAS_ALLOWED[0])}"), "unchecked command form: run gh alias set as a plain command")

    def test_another_alias_is_allowed(self):
        for command in ALIAS_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))


class AliasImportTest(GateTestCase):
    def test_an_alias_import_is_denied(self):
        for command in ALIAS_IMPORT_DENIED:
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "gh alias import is denied")

    def test_an_alias_import_is_denied_when_wrapped_or_in_a_substitution(self):
        for command in ALIAS_IMPORT_DENIED:
            with self.subTest(command=command):
                self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run gh alias import as a plain command")
                for wrapped in (f"echo $({command})", f"echo `{command}`"):
                    self.assertIsNotNone(self.denial(self.gate(wrapped)))

    def test_an_alias_import_is_denied_when_the_command_cannot_be_parsed(self):
        self.assert_denied(self.gate('gh alias import f "open'), "gh alias import is denied: the command cannot be parsed")

    def test_the_other_alias_commands_are_allowed(self):
        for command in ("gh alias list", "gh alias delete pc", "gh alias --help", "gh alias set --help"):
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))


class DispatchFlagTest(DispatchGateCase):
    SPELLINGS = (
        "orca orchestration --json worker-start --spec x --agent claude", "orca --json orchestration worker-start --spec x",
        "orca --environment e orchestration --json worker-start --spec x", "orca --pairing-code c orchestration worker-start --spec x",
        "orca-dev --json orchestration worker-start --spec x", "orca orchestration --task t worker-start", "orca orchestration --run r --agent claude worker-start",
        "orca --task t orchestration --spec x worker-start --agent claude", "/usr/bin/orca -- orchestration worker-start --spec x",
    )

    def test_every_spelling_is_denied_without_a_record(self):
        for command in self.SPELLINGS:
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "no pre-dispatch record")

    def test_every_spelling_is_denied_as_a_wrapped_form(self):
        for command in self.SPELLINGS:
            with self.subTest(command=command):
                self.assert_denied(self.gate(f"bash -c {shlex.quote(command)}"), "unchecked command form: run orchestration worker-start as a plain command")

    def test_every_spelling_is_allowed_with_a_passing_record(self):
        self.pd_record()
        for command in self.SPELLINGS:
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))

    def test_the_plain_exemptions_and_other_orchestration_commands_stay_allowed(self):
        for command in ("orca --json orchestration send --to t", "orca orchestration worker-start --retry-of t1", "orca orchestration worker-start -h"):
            with self.subTest(command=command):
                self.assert_allowed(self.gate(command))

    def test_the_exemptions_are_for_the_plain_form_only(self):
        # The old gate denied these (an unchecked form); an exemption must not allow them.
        for command in ("orca --json orchestration worker-start --retry-of t1", "orca --json orchestration worker-start --retry-of=t1",
                        "orca --json orchestration worker-start --help", "orca --environment e orchestration worker-start -h",
                        "orca orchestration --json worker-start --retry-of t1", "orca --environment e orchestration worker-start --retry-of t1"):
            with self.subTest(command=command):
                self.assert_denied(self.gate(command), "no pre-dispatch record")

    def test_a_lone_worker_start_word_in_a_command_that_cannot_be_parsed_is_denied(self):
        self.assert_denied(self.gate('$ORCA $SUB worker-start "open'), "no pre-dispatch record: the command cannot be parsed")


if __name__ == "__main__":
    unittest.main()
