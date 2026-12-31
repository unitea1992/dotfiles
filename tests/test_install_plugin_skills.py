import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "install"

PLAIN_PATH = "/usr/bin:/bin"

# プラグインの skills/ の見立て。alpha・beta はスキル、notskill は SKILL.md がないので対象外。
PLUGIN_SKILLS = ["alpha", "beta"]
HARNESS_ROOTS = [".dsh/skills", ".kiro/skills", ".codex/skills"]
NATIVE_ROOTS = [".agents/skills", ".claude/skills", ".gemini/config/skills"]


def run_install(home: Path, src: Path, *args: str) -> subprocess.CompletedProcess:
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PSTACK_SKILLS_SRC": str(src),
        # ハーネスの有無は一時 HOME の中だけで決める（実行環境の codex 等に引きずられないように）。
        "PATH": PLAIN_PATH,
    }
    return subprocess.run(
        [str(INSTALL), *args], capture_output=True, text=True, env=env, check=True
    )


def make_plugin(root: Path) -> Path:
    """配布元の skills/ と、リンクしてはいけない隣の hooks/ を作る。"""
    skills = root / "plugin" / "skills"
    for name in PLUGIN_SKILLS:
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
    (skills / "notskill").mkdir()
    (skills / "notskill" / "README.md").write_text("not a skill\n")
    hooks = root / "plugin" / "hooks"
    hooks.mkdir()
    (hooks / "hooks.json").write_text("{}\n")
    return skills


def entries(path: Path) -> dict[str, str]:
    """フォルダの中身を「名前 -> リンク先（実体なら空）」で返す。"""
    if not path.is_dir():
        return {}
    out = {}
    for entry in sorted(path.iterdir()):
        out[entry.name] = os.readlink(entry) if entry.is_symlink() else ""
    return out


class PluginSkillsLinkTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.src = make_plugin(root)

    def kiro(self, name: str) -> Path:
        return self.home / ".kiro" / "skills" / name

    def prepare_harnesses(self, with_kiro: bool = True, with_codex: bool = True):
        """既存のハーネスを再現する（Kiro は共有スキルへのリンク、Codex は .system を持つ）。"""
        if with_kiro:
            (self.home / ".kiro" / "skills").mkdir(parents=True)
            (self.home / "shared").mkdir()
            os.symlink("../../shared/orca-cli", self.kiro("orca-cli"))
        if with_codex:
            (self.home / ".codex" / "skills" / ".system").mkdir(parents=True)
            (self.home / ".codex" / "skills" / ".system" / "SKILL.md").write_text("x\n")

    def test_dry_run_changes_nothing(self):
        self.prepare_harnesses()
        before = {p: entries(self.home / p) for p in HARNESS_ROOTS}
        res = run_install(self.home, self.src, "--dry-run")
        self.assertIn(f"張る  {self.kiro('alpha')} -> {self.src / 'alpha'}", res.stdout)
        self.assertIn(f"張る  {self.kiro('beta')} -> {self.src / 'beta'}", res.stdout)
        self.assertNotIn("張った", res.stdout)
        self.assertNotIn("notskill", res.stdout)
        self.assertNotIn(str(self.src.parent / "hooks"), res.stdout)
        self.assertEqual(before, {p: entries(self.home / p) for p in HARNESS_ROOTS})
        self.assertFalse((self.home / ".dsh").exists())

    def test_links_skills_and_preserves_foreign_entries(self):
        self.prepare_harnesses()
        res = run_install(self.home, self.src)
        for name in PLUGIN_SKILLS:
            self.assertEqual(os.readlink(self.kiro(name)), str(self.src / name))
            self.assertEqual(
                os.readlink(self.home / ".codex" / "skills" / name), str(self.src / name)
            )
        # 元からあったものはそのまま。
        self.assertEqual(os.readlink(self.kiro("orca-cli")), "../../shared/orca-cli")
        self.assertTrue(
            (self.home / ".codex" / "skills" / ".system" / "SKILL.md").is_file()
        )
        self.assertFalse(self.kiro("notskill").exists())
        self.assertFalse(self.kiro("hooks").exists())
        self.assertIn("張った", res.stdout)
        self.assertNotIn(f"残す  {self.kiro('alpha')}", res.stdout)

    def test_missing_harness_is_left_clean(self):
        """ハーネスを入れていないマシンでは、その skills/ を作らない。"""
        self.prepare_harnesses(with_kiro=False, with_codex=False)
        res = run_install(self.home, self.src)
        self.assertFalse((self.home / ".dsh").exists())
        self.assertFalse((self.home / ".kiro").exists())
        # install 自体は Codex 用の指示ファイルを置くので ~/.codex はできるが、skills/ は作らない。
        self.assertTrue((self.home / ".codex" / "AGENTS.md").is_symlink())
        self.assertFalse((self.home / ".codex" / "skills").exists())
        self.assertNotIn("外部スキル ", res.stdout)

    def test_codex_detected_by_codex_state_not_by_directory(self):
        """install 自身が作る ~/.codex/AGENTS.md を Codex 導入済みと見なさない（2 回目以降も）。"""
        for _ in range(3):
            res = run_install(self.home, self.src)
            self.assertTrue((self.home / ".codex" / "AGENTS.md").is_symlink())
            self.assertFalse((self.home / ".codex" / "skills").exists())
            self.assertNotIn(".codex/skills", res.stdout)
        # Codex 固有の設定があれば導入済みと見なす。
        (self.home / ".codex" / "config.toml").write_text("model = \"x\"\n")
        run_install(self.home, self.src)
        self.assertTrue((self.home / ".codex" / "skills" / "alpha").is_symlink())

    def test_missing_source_is_skipped(self):
        self.prepare_harnesses()
        res = run_install(self.home, self.home / "nowhere")
        self.assertIn("配布元なし", res.stdout)
        self.assertEqual(list((self.home / ".kiro" / "skills").iterdir()), [self.kiro("orca-cli")])
        self.assertFalse((self.home / ".codex" / "skills" / "alpha").exists())

    def test_stale_plugin_links_are_pruned_and_foreign_kept(self):
        self.prepare_harnesses()
        links = self.home / ".kiro" / "skills"
        os.symlink(self.src / "renamed-away", links / "renamed-away")
        os.symlink(self.src / "alpha", links / "old-alias")
        os.symlink(self.home / "shared" / "missing", links / "broken-foreign")
        run_install(self.home, self.src, "--dry-run")
        self.assertTrue((links / "renamed-away").is_symlink())  # dry-run では外さない
        res = run_install(self.home, self.src)
        self.assertIn("外した", res.stdout)
        self.assertFalse((links / "renamed-away").exists())
        self.assertFalse((links / "old-alias").exists())
        self.assertTrue((links / "broken-foreign").is_symlink())
        self.assertEqual(os.readlink(self.kiro("orca-cli")), "../../shared/orca-cli")

    def test_rerun_is_idempotent(self):
        self.prepare_harnesses()
        run_install(self.home, self.src)
        before = {p: entries(self.home / p) for p in HARNESS_ROOTS}
        res = run_install(self.home, self.src)
        self.assertNotIn("張った", res.stdout)
        self.assertNotIn("外した", res.stdout)
        for name in PLUGIN_SKILLS:
            self.assertNotIn(f"残す  {self.kiro(name)}", res.stdout)
        self.assertEqual(before, {p: entries(self.home / p) for p in HARNESS_ROOTS})

    def test_user_directory_with_same_name_is_not_overwritten(self):
        self.prepare_harnesses()
        (self.home / ".kiro" / "skills").mkdir(parents=True, exist_ok=True)
        custom = self.kiro("alpha")
        custom.mkdir()
        (custom / "SKILL.md").write_text("mine\n")
        run_install(self.home, self.src)
        self.assertTrue(custom.is_dir())
        self.assertEqual((custom / "SKILL.md").read_text(), "mine\n")
        self.assertFalse(custom.is_symlink())
        dry = run_install(self.home, self.src, "--dry-run")
        self.assertIn(f"残す  {custom}（上書きしない）", dry.stdout)

    def test_native_roots_do_not_receive_plugin_skills(self):
        """プラグインを自前で読むハーネス側へは置かない（二重読み込み防止）。"""
        self.prepare_harnesses()
        run_install(self.home, self.src)
        for rel in NATIVE_ROOTS:
            names = [p.name for p in (self.home / rel).iterdir()]
            self.assertNotIn("alpha", names)
            self.assertNotIn("beta", names)
        # install 自体が張る共有スキルは従来どおり。
        self.assertTrue((self.home / ".agents" / "skills" / "worker-routing").is_symlink())


if __name__ == "__main__":
    unittest.main()
