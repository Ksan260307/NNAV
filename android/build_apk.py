"""Android 版（APK）を作る。

    python build_apk.py             out/ に作る
    python build_apk.py --new-key   署名鍵がまだないとき。はじめの 1 回だけ
    python build_apk.py --debug     試験用。PC の Chrome から中の画面を調べられる（配らない）

要るもの: JDK 17 以上と Android SDK（build-tools と platforms）。
SDK は ANDROID_HOME、JDK は JAVA_HOME で場所を教える。なければ、となりのフォルダの tools/android も探す。

署名鍵は、このリポジトリの外（APK_KEYS で変えられる）に置く。なくすと、入れてあるアプリを新しい版にできなくなる。
"""
import argparse
import os
import secrets
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

NAME = 'nnav'
HOME = Path(__file__).resolve().parent
APP, NEAR = HOME / 'app', HOME.parent.parent
KEYS = Path(os.environ.get('APK_KEYS') or (Path(HOME.anchor) / 'git' if os.name == 'nt' else Path.home()) / 'AndroidKeys') / NAME


def run(*command) -> str:
    done = subprocess.run([str(part) for part in command], capture_output=True, text=True, encoding='utf-8', errors='replace', cwd=HOME)
    if done.returncode:
        raise SystemExit(f'{Path(str(command[0])).name} が失敗しました\n{done.stdout}{done.stderr}'[:6000])
    return done.stdout


def newest(folder: Path, need: str) -> Path | None:
    number = lambda place: [int(part) if part.isdigit() else 0 for part in place.name.removeprefix('android-').split('.')]
    return max((place for place in folder.glob('*') if (place / need).exists()), key=number, default=None)


def sdk() -> tuple[Path, Path, Path]:
    """build-tools、android.jar、JDK の bin"""
    homes = [os.environ.get('ANDROID_HOME'), os.environ.get('ANDROID_SDK_ROOT'), *sorted(NEAR.glob('*/tools/android')), Path(os.environ.get('LOCALAPPDATA', '')) / 'Android/Sdk']
    for home in (Path(home) for home in homes if home):
        tools, platform = newest(home / 'build-tools', 'lib/d8.jar'), newest(home / 'platforms', 'android.jar')
        if tools and platform:
            javac = shutil.which('javac', path=str(Path(os.environ['JAVA_HOME']) / 'bin') if os.environ.get('JAVA_HOME') else str(home / 'jdk/bin')) or shutil.which('javac')
            if not javac:
                raise SystemExit('JDK が見つかりません。JAVA_HOME で場所を教えてください。')
            return tools, platform / 'android.jar', Path(javac).parent
    raise SystemExit('Android SDK が見つかりません。ANDROID_HOME で場所を教えてください。')


def key(java: Path, new: bool) -> tuple[Path, Path]:
    store, word = KEYS / 'key.p12', KEYS / 'password.txt'
    if store.is_file():
        if new:
            raise SystemExit(f'署名鍵は、もうあります: {store}')
    elif not new:
        raise SystemExit(f'署名鍵がありません: {store}\n前に作った鍵があれば、そこへ戻してください。はじめて作るときだけ --new-key を付けます。')
    else:
        KEYS.mkdir(parents=True, exist_ok=True)
        word.write_text(secrets.token_hex(24), 'utf-8')
        run(java / 'keytool', '-genkeypair', '-keystore', store, '-storetype', 'PKCS12', '-storepass:file', word, '-alias', 'app', '-keyalg', 'RSA', '-keysize', '3072', '-validity', '18250', '-dname', f'CN={NAME}')
        print(f'署名鍵を作りました: {store}')
    return store, word


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--new-key', action='store_true', help='署名鍵を作る（はじめの 1 回だけ）')
    parser.add_argument('--debug', action='store_true', help='試験用。中の画面を調べられるようにする')
    options = parser.parse_args()
    tools, jar, java = sdk()
    store, word = key(java, options.new_key)
    tool = lambda name: shutil.which(name, path=str(tools)) or tools / name
    jars = lambda name, main, *rest: run(java / 'java', '-cp', tools / 'lib' / name, main, *rest)
    space = '{http://schemas.android.com/apk/res/android}'
    manifest = ElementTree.parse(APP / 'AndroidManifest.xml').getroot()
    version, oldest = manifest.get(space + 'versionName'), manifest.find('uses-sdk').get(space + 'minSdkVersion')
    with tempfile.TemporaryDirectory(prefix='apk-') as place:
        work = Path(place)
        for part in ('assets', 'gen', 'classes', 'dex'):
            (work / part).mkdir()
        shutil.copytree(APP / 'www', work / 'assets/www')
        target = work / 'gen/Target.java'
        target.write_text(f'package io.github.ksan260307.nnav;\nfinal class Target {{ static final boolean DEBUG = {str(options.debug).lower()}; }}\n', 'utf-8')
        run(tool('aapt2'), 'compile', '--dir', APP / 'res', '-o', work / 'res.zip')
        run(tool('aapt2'), 'link', '-o', work / 'bare.apk', '-I', jar, '--manifest', APP / 'AndroidManifest.xml', '--java', work / 'gen', '-A', work / 'assets', work / 'res.zip')
        run(java / 'javac', '-J-Duser.language=en', '-encoding', 'UTF-8', '-source', '8', '-target', '8', '-nowarn', '-bootclasspath', os.pathsep.join((str(jar), str(tools / 'core-lambda-stubs.jar'))), '-d', work / 'classes',
            *(APP / 'src').rglob('*.java'), *(work / 'gen').rglob('*.java'))
        jars('d8.jar', 'com.android.tools.r8.D8', '--release', '--min-api', oldest, '--lib', jar, '--output', work / 'dex', *(work / 'classes').rglob('*.class'))
        with zipfile.ZipFile(work / 'bare.apk', 'a', zipfile.ZIP_DEFLATED) as apk:
            apk.write(work / 'dex/classes.dex', 'classes.dex')
        run(tool('zipalign'), '-f', '-p', '4', work / 'bare.apk', work / 'aligned.apk')
        jars('apksigner.jar', 'com.android.apksigner.ApkSignerTool', 'sign', '--ks', store, '--ks-pass', f'file:{word}', '--ks-key-alias', 'app', '--min-sdk-version', oldest,
             '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true', '--v3-signing-enabled', 'true', '--v4-signing-enabled', 'false', '--out', work / 'done.apk', work / 'aligned.apk')
        jars('apksigner.jar', 'com.android.apksigner.ApkSignerTool', 'verify', '--min-sdk-version', oldest, work / 'done.apk')
        out = HOME / 'out' / f'{NAME}-{version}{"-debug" if options.debug else ""}.apk'
        out.parent.mkdir(exist_ok=True)
        shutil.copyfile(work / 'done.apk', out)
    print(f'{out}（{out.stat().st_size / 1024:.0f} KB）')


if __name__ == '__main__':
    main()
