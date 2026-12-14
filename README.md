<h1 align="center">godot-look-check</h1>

<h3 align="center">Godot 4 のシーンを決まったカメラで撮り、見た目を数値で測り、目標の範囲と承認済みの基準画像に照らして合否を出す計測ハーネス。</h3>

<p align="center">
  日本語 ・ <a href="README.en.md">English</a>
</p>

<p align="center">
  <img alt="license MIT" src="https://img.shields.io/badge/license-MIT-1859d1?style=flat-square">
  <img alt="Godot 4.7" src="https://img.shields.io/badge/Godot-4.7-478cbf?style=flat-square">
  <img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10%E2%80%933.13-666666?style=flat-square">
</p>

> **Status: work in progress** — 撮影・計測・判定・基準の管理・CI の部品はそろい、Windows（Vulkan、Forward+）と GitHub Actions の Linux（xvfb と Mesa llvmpipe、Compatibility）で、撮影から判定まで動いた（[実測](#linux-の-ci-での撮影)）。

<p align="center">
  <img src="docs/images/hero.png" alt="look-check の HTML レポート。day_wide は FAIL。基準・今回・差分のヒートマップ、規則ごとの値と直し方のヒント、輝度のヒストグラムと目標の帯" width="960">
</p>

<p align="center"><sub>デモのシーンを撮って判定した、実際の HTML レポート（<code>scripts/make_figures.py</code> が作る）。この回は岩を 1 つ動かし露出を上げた。平均輝度 0.540 が昼の目標 0.38〜0.50 を外れ、基準との SSIM も落ちたので FAIL。差分のヒートマップで動いた岩が光り、表の右の列に直し方の見当（「露出を約 0.64 EV 下げる」）が出る。</sub></p>

---

「暗い」「少し黄色い」「前のほうがよかった」を、言葉の議論で終わらせないための道具。
同じシーンを、同じ解像度・同じコマ・同じ乱数で撮り、名前のついた指標（`luma.mean`、`clip.high`、`white.cct_grayworld` など）で測り、設定ファイルに書いた範囲と、前に承認した画像からの差で合否を決める。結果は JSON と終了コードで返るので、人だけでなく AI エージェントや CI が「直す → 撮る → 測る」を回せる。

- **撮影**（Godot 側、`addons/look_check/`）: シーンを SubViewport の中に置き、決まった大きさで、固定 fps でアニメと物理を進めてから 1 コマ撮る。PNG と、線形の HDR（EXR と NumPy の `.npy`）を書く。窓は最小化・フォーカスなしで起動し、デスクトップには何も出ない。
- **解析**（Python、NumPy と Pillow だけ）: 輝度・露出・白飛びと黒つぶれ・コントラスト・彩度・色温度と色かぶり・シャープネス・HDR。画像どうしの SSIM、CIEDE2000、Lab の差、ヒストグラムの距離、差分のヒートマップ。LPIPS は任意の extra。
- **判定**: TOML か JSON に、撮影点ごとの目標の範囲と基準からの許容差を書く。合否・理由・直し方の見当を `result.json`、HTML、Markdown に出し、終了コード 0 / 1 / 2 を返す。
- **基準の管理**: 承認した画像を、作ったときの Godot の版・GPU・設定のハッシュ・git の commit・メモと一緒に置き、`look-check baseline log` で「どの commit で見た目が変わったか」をたどる。

## 何が解けるのか

| 起きること | よくある手段 | look-check |
| --- | --- | --- |
| 「暗い」「明るすぎる」で議論が終わらない | 目で見て直す | 輝度の平均・百分位を、目標の範囲（例: 昼は 0.38〜0.50）で判定する。外れたら何 EV 動かせばよいかの見当も出す |
| 撮るたびに絵が違う（窓の大きさ、経過時間、物理の進み） | 手でスクリーンショット | SubViewport で解像度を固定し、`--fixed-fps` で 1 コマずつ進め、乱数の種を固定する。同じ機械では同じ画像になる（3 つの撮影点で、2 回の撮影がビット単位で一致した） |
| 画像の差分ツールは「露出」や「色温度」を知らない | 画素の差だけを見る | 画素の差（SSIM、CIEDE2000）と、見た目の指標の差（`delta.luma.mean` など）を両方出す |
| 平均の SSIM では、小物が 1 つ動いても通ってしまう | SSIM のしきい値 | 32 px の区画ごとの最小値（`ssim.worst_block`）も見る。岩を 1 つ動かすと、平均 0.990 のまま区画の最小が 0.144 に落ちる |
| 撮影のたびに Godot の窓が出て、作業中の画面のフォーカスを奪う | 画面外の座標に置く（Godot が画面内に戻す） | 最小化・フォーカスなしで起動し、ランナーが自分で描く（`RenderingServer.force_draw`）。181 回の監視で前面の窓は一度も変わらなかった |
| AI エージェントに「見た目がよくなったか」を判断させられない | 画像を見せて聞く | 合否・規則ごとの値・機械が読む提案（`suggest.exposure_ev`）を JSON で返す |
| いつ・なぜ見た目が変わったのか分からない | コミットの履歴を目で探す | 基準の画像の横に、作った commit・Godot の版・GPU・メモを置き、`baseline log` が git から変更の履歴を出す |

## インストール

```bash
pip install git+https://github.com/khrtz/godot-look-check
```

Godot の側は、`addons/look_check/` を自分のプロジェクトの `addons/` にコピーする（プラグインの有効化は要らない。ランナーのシーンを撮影のときだけ起動する）。

```bash
git clone https://github.com/khrtz/godot-look-check
cp -r godot-look-check/addons/look_check <your-project>/addons/
```

Godot 4.7（公式の stable）で確かめた。それより前の版は確かめていない。Godot の実行ファイルは `--godot`、設定の `[capture] godot`、環境変数 `GODOT`、`PATH` の順に探す。Python は 3.10〜3.13。

デモを動かすには、このリポジトリを開いて、CC0 の素材（Poly Haven の HDRI 2 枚とテクスチャ 2 組、計 9 MB）を取得する。

```bash
python scripts/fetch_assets.py
look-check run -c demo/look_check.toml
```

## 最小の使用例

### 設定ファイル

`demo/look_check.toml`（抜粋）:

```toml
[project]
path = ".."                          # project.godot のあるフォルダ
scene = "res://demo/demo.tscn"

[capture]
width = 1280
height = 720
fps = 30                             # 1 コマ = 1/30 秒
frames = 90                          # 3 秒進めてから撮る
seed = 1
hdr = true
jobs = 3                             # 同時に動かす Godot の数

[paths]
baseline = "baseline"
out = "../out/look-check"

[defaults.targets]                   # 全部の撮影点に効く
"clip.high" = { max = 0.01 }
"blocks.dark" = { max = 0.02 }

[defaults.baseline]
ssim = { min = 0.995 }
"ssim.worst_block" = { min = 0.95 }
"delta_e.p95" = { max = 2.0 }

[[shot]]
name = "day_wide"
camera = "Cameras/Wide"              # シーンの中の Camera3D
params = { time = "day" }            # シーンの look_check_apply(params) に渡る
[shot.targets]
"luma.mean" = [0.38, 0.50]
"white.cct_grayworld" = [5200, 7200]

[[shot]]
name = "dusk_wide"
camera = "Cameras/Wide"
params = { time = "dusk" }
[shot.targets]
"luma.mean" = [0.30, 0.42]
[shot.reference]                     # 自分で用意する参考画像（リポジトリには入れない）
image = "refs/dusk_reference.png"
"delta.luma.mean" = { abs_max = 0.08 }
```

### 実行

露出をわざと上げた版（`--param break=overexposed`）で実行したときの実際の出力（一部を略した）:

```
$ look-check run -c demo/look_check.toml --shot day_wide --param break=overexposed
look-check: FAIL  0 pass, 1 fail, 0 error  (profile windows-forward_plus)
  day_wide             fail
      contrast.rms = 0.0789 (expected >= 0.08): below 0.08
        -> too flat: stronger key light against fill, less fog/haze, more SSAO
      luma.mean = 0.6647 (expected 0.38..0.5): above 0.5
        -> lower exposure (or the key/fill light) by about 1.30 EV (estimate through the sRGB curve; ...)
      ssim = 0.9336 (expected >= 0.995): below 0.995
        -> the frame differs from the approved baseline; open the diff heatmap. If the change is
           intended, approve it: look-check baseline update --shot day_wide --note "why"
      ...
report: out/look-check/20261214-005601-e128b2d7/report.html
$ echo $?
1
```

実行のたびに `out/look-check/<日時>-<commit>/` ができ、`shots/`（PNG・EXR・`.npy`・meta.json・Godot のログ）、`diff/`（ヒートマップ）、`result.json`、`report.html`、`report.md`、`summary.md`（PR のコメント用）が入る。

### Python から

```python
from look_check import measure, compare

m = measure("demo/baseline/windows-forward_plus/day_wide.png")
m["luma.mean"], m["exposure.ev"], m["white.cct_grayworld"]
# (0.4688, 0.0162, 5785.1)

c = compare("this_run.png", "baseline.png")           # 同じ構図: SSIM、CIEDE2000、差分の地図
c["ssim"], c["ssim.worst_block"], c["delta_e.p95"]
c.heatmap("this_run.png").save("diff.png")

r = compare("this_run.png", "my_reference.png", pixelwise=False)   # 別の絵: 分布だけ
r["delta.luma.mean"], r["hist.emd"], r["lab.db"]
```

画像ファイルだけを測る・比べるコマンドもある（Godot は要らない）:

```
$ look-check measure shot.png --rule luma.mean=0.38:0.50 --json
$ look-check compare shot.png baseline.png --heatmap diff.png --rule ssim=0.99:
$ look-check list-metrics
```

## API の要点

| 名前 | 役割 |
| --- | --- |
| `measure(image, hdr=None, params=MetricParams())` → `Measurement` | 1 枚の指標。`values` は名前つきの float、`histogram` は輝度の 64 区分 |
| `compare(image, other, pixelwise=True)` → `Comparison` | 2 枚の比較。`pixelwise=False` なら大きさや構図の違う参考画像とも比べられる。`.heatmap()` |
| `load_config(path, overrides)` → `Config` | 設定ファイルを読む。未知の指標名・未知のキーは、名前を挙げた `ConfigError` になる |
| `run(cfg, godot="", jobs=None)` → `RunResult` | 撮影 → 測定 → 比較 → 判定 → レポート。`exit_code`、`to_dict()` |
| `check_rules(values, rules, section)` → `[Check]` | 規則の判定。`Check` は `ok`、`message`、`hint`、`suggest` を持つ |
| `MetricParams`、`CompareParams` | 調整値（ブロックの大きさ、白飛びのしきい値、SSIM の窓など）。既定値の根拠はコメントに書いた |

コマンド: `look-check run | capture | measure | compare | baseline update | baseline log | list-metrics`。

終了コード: **0** 全部合格、**1** 規則のどれかが不合格、**2** 撮影に失敗した撮影点がある（または必須の参考画像がない）、**3** 使い方・設定の誤り。

### 撮影点の書き方

| キー | 意味 |
| --- | --- |
| `camera` | シーンの中の Camera3D の NodePath |
| `position`、`look_at`、`rotation_degrees`、`fov`、`near`、`far` | カメラを置き直す（`camera` がなければ新しく作る） |
| `params` | シーンに渡す値。シーンの根か、グループ `look_check` の Node に `look_check_apply(params: Dictionary)` があれば、`_ready` の後、最初のコマの前に呼ぶ。`params.seed` と `params.shot` も入る。シーンは `get_meta("look_check_params")` で `_ready` の中からも読める |
| `set` | プロパティの上書き。`"WorldEnvironment:environment:tonemap_exposure" = 0.8` のように `NodePath:property` で書く。配列は元の型（Color、Vector3）に直す。`look_check_apply` の後に効く |
| `frames` | この撮影点だけコマ数を変える |
| `targets`、`baseline`、`reference` | 規則。`[min, max]` か `{ min, max, abs_max }` |

コマンドラインの `--param key=value` と `--set Node:prop=value` は全部の撮影点に足される。設定を書き換えずに値を試すのに使う。

## 指標

| 名前 | 内容 |
| --- | --- |
| `luma.mean / median / p01…p99 / std` | sRGB の値に Rec.709 の重み（0.2126, 0.7152, 0.0722）をかけた明るさ。見た目の明るさに近く、目標の範囲はこの単位で書く |
| `lum.mean`、`lum.log_avg` | 線形に戻した BT.709 の相対輝度 Y の平均と対数平均 |
| `exposure.ev` | log2(対数平均 Y / 0.18)。0 なら平均が中間の灰色、+1 で 1 段明るい |
| `clip.high`、`clip.low` | いちばん明るいチャンネルが 250/255 以上（白飛び）、5/255 以下（黒つぶれ）の画素の割合 |
| `blocks.dark`、`blocks.bright` | 40×40 px の区画の平均が 0.08 未満（大きな黒い面）、0.92 超の区画の割合 |
| `contrast.rms`、`contrast.dynamic_range_ev`、`contrast.local` | 明るさの標準偏差、Y の 1〜99 % の段数、15 px の窓の局所標準偏差の平均 |
| `color.saturation`、`color.chroma`、`color.L / a / b` | HSV の彩度、CIELAB の彩度 C* と平均 |
| `white.cct_grayworld`、`white.cct_whitepatch` | 線形の平均色（グレーワールド）、明るい上位 2 % の色の相関色温度（McCamy の式） |
| `white.cast_a`、`white.cast_b`、`white.cast`、`white.rg`、`white.bg` | 平均色を L* 50 にしたときの a*、b* とその長さ（色かぶり）、R/G、B/G |
| `sharpness.laplacian_var`、`sharpness.tenengrad` | ラプラシアンの分散、Sobel の勾配の二乗平均（どちらも ×1000） |
| `hdr.max / p99 / log_avg / over_1 / dynamic_range_ev` | 線形の HDR のコマ（露出の後、トーンマップの前）から |

比較（`baseline` と `reference` の規則で使う）: `ssim`、`ssim.worst_block`、`delta_e.mean / p95 / worst_block`、`changed`（CIEDE2000 が 5 を超える画素の割合）、`lab.dL / da / db / dL_std`、`hist.emd / chi2 / bhattacharyya / intersection`、`lpips`（extra）、`delta.<指標>`（今回 − 相手）。全部の説明は `look-check list-metrics`。

<p align="center"><img src="docs/images/metrics.png" alt="左: 昼の撮影点の輝度のヒストグラム。承認版は平均 0.469 で目標の帯 0.38〜0.50 の中、露出過多は 0.665、露出不足は 0.293。中: 露出過多の夕方で白飛びした画素を赤で示す。clip.high 0.0113。右: グレーワールドの色温度。昼 5785 K、夕方 5331 K、暖色に崩した昼 4618 K は目標の帯の外" width="960"></p>

<p align="center"><sub>指標の見え方。左: 昼の撮影点の輝度のヒストグラムと目標の帯。中: 露出過多の夕方の、白飛びした画素（赤）。右: 撮影点ごとのグレーワールドの色温度と目標の帯。どれもデモの実測。</sub></p>

## 基準（baseline）の管理

```
demo/baseline/
  windows-forward_plus/          # profile = <OS>-<描画方式>。別の GPU 経路の画像とは比べない
    day_wide.png                 # 承認した画像
    day_wide.json                # Godot の版、GPU、設定のハッシュ、commit、メモ、指標
  history.jsonl                  # 更新のたびに 1 行（追記だけ）
```

手順:

1. `look-check run -c look_check.toml` で落ちる。レポートの差分のヒートマップと数値を見る。
2. 意図した変更なら承認する。目標の範囲を外れている撮影点は、`--force` なしでは承認できない。

   ```bash
   look-check baseline update -c look_check.toml --shot day_wide --note "太陽を 5° 下げた"
   ```

3. シーンの変更と基準の画像を同じ commit にする。PR では GitHub の画像の差分で基準の変化が見え、look-check のコメントに数値が出る。レビューで承認する。
4. あとから `look-check baseline log` で、基準を変えた commit を新しい順に、そのときのメモと数値つきで出す（sidecar の JSON を `git show <commit>:` で読む）。

```
$ look-check baseline log -c demo/look_check.toml --shot day_wide
windows-forward_plus / day_wide
  eb5bb6efd1   2026-12-14 luma 0.469  ssim-prev -  feat: capture add-on, ...  [first baseline of the demo]
```

基準は profile（`windows-forward_plus`、`linux-gl_compatibility` など）ごとに持つ。同じ profile でも Godot の版・GPU・撮影点の設定が承認のときと違うと、レポートに注意を出す（不合格にはしない）。画像が多いリポジトリでは `demo/baseline/**/*.png` を Git LFS に入れるとよい。

## エージェントのループに組み込む

エージェントには次の約束だけを渡せばよい。

- `look-check run -c look_check.toml --json -q` を実行し、標準出力の JSON を読む（ログは標準エラー）。
- `exit_code` が 0 なら終わり。1 なら `shots[].failed[]` の `message`・`hint`・`suggest` を見て直す。2 なら `shots[].capture.error` と `<shot>.log` を見る。
- 意図して見た目を変えたときだけ `look-check baseline update --shot ... --note ...`。目標を外れたままでは承認できない。

`examples/agent_loop.py` は、この約束だけで露出を直す最小の例（変える値はデモの露出 1 つで、`--set` で渡す）。実際の出力:

```
$ python examples/agent_loop.py --start-exposure 2.0
step 1: exposure 2.000  luma.mean 0.670  exit 1  failed targets: ['contrast.rms', 'luma.mean']
step 2: exposure 0.802  luma.mean 0.483  exit 0  failed targets: none
targets met
```

1 回目の `suggest.exposure_ev`（sRGB の曲線だけから見積もった −1.32 EV）で、2 回目に目標に入った。AgX のトーンマップは明るい側を圧縮するので、見積もりは目安で、必ず撮り直して測る。

`result.json` の要点:

```json
{
  "schema": "look-check/result/1",
  "ok": false, "exit_code": 1,
  "counts": {"pass": 0, "fail": 1, "error": 0},
  "profile": "windows-forward_plus",
  "environment": {"godot": "4.7-stable (official)", "adapter": "...", "git": {"commit": "...", "dirty": false}},
  "shots": [{
    "name": "day_wide", "status": "fail",
    "metrics": {"luma.mean": 0.6647, "...": 0},
    "failed": [{"section": "targets", "metric": "luma.mean", "value": 0.6647, "expected": "0.38..0.5",
                "hint": "lower exposure ... by about 1.30 EV ...", "suggest": {"exposure_ev": -1.3}}],
    "baseline": {"status": "compared", "values": {"ssim": 0.9336, "...": 0}},
    "files": {"current": "shots/day_wide.png", "baseline": "baseline/day_wide.png", "diff": "diff/day_wide.png"}
  }],
  "next_steps": ["day_wide: luma.mean: lower exposure ..."]
}
```

## CI に組み込む

再利用できるワークフロー（呼ぶ側のリポジトリに書く）:

```yaml
jobs:
  look:
    uses: khrtz/godot-look-check/.github/workflows/look-check.yml@main
    with:
      config: look_check.toml
      rendering-method: gl_compatibility   # GPU のないランナー: Mesa llvmpipe
      pre-run: python tools/fetch_assets.py
    permissions:
      contents: read
      pull-requests: write
```

手順を自分で並べるなら composite action を使う:

```yaml
- uses: actions/checkout@v4
- uses: khrtz/godot-look-check@main
  with:
    config: look_check.toml
    godot-version: 4.7-stable
    comment: "true"        # PR に合否の表をコメント（同じコメントを更新する）
    fail-on: fail          # fail | error | never
```

action がすること: Python と look-check を入れる、xvfb と Mesa を入れる、Godot の公式ビルドを取得してキャッシュする、`xvfb-run look-check run --window normal` を実行する、`summary.md` をジョブの要約に書く、撮影した画像・ヒートマップ・HTML レポートを artifact に上げる、PR に表（撮影点・合否・平均輝度・基準との SSIM・ΔE00・最初の不合格の理由）をコメントする、終了コードで step を落とす。

CI の基準は CI の profile（例: `linux-gl_compatibility`）で作る。CI の artifact を取ってきて `look-check baseline update --run <artifact のフォルダ> --all --note ...` で承認し、commit する。

## 仕組み

<p align="center"><img src="docs/images/pipeline.png" alt="工程: look_check.toml → Godot のランナー（SubViewport、固定 fps、種、最小化）→ 測定 → 比較 → 判定（result.json、レポート、終了コード）。判定から設定へ戻る点線: エージェントや CI が直して撮り直す" width="960"></p>

1. **撮影点ごとに Godot を 1 つ起動する。** `godot --path <project> --fixed-fps <fps> --disable-vsync --audio-driver Dummy res://addons/look_check/runner.tscn -- --look-check-job=<job.json>`。`jobs` 個まで同時に動かし、落ちた・時間切れの撮影点はエラーとして記録して、ほかは続ける。
2. **窓。** 撮影の間だけ、`project.godot` の隣に `override.cfg` を置く（`display/window/size/mode=1` で最小化、`no_focus`、64×64）。最小化した窓は Godot が描かないので、ランナーが各コマの最後に `RenderingServer.force_draw(true, delta)` を呼ぶ。利用者の `override.cfg` があれば退避して末尾に足し、終わったら戻す。ロックファイルで 2 つの look-check が同時に書き換えないようにし、プロセスが消えた古いロックは次の実行で片づける。
3. **シーン。** SubViewport（指定の大きさ）の中にシーンを置き、プロジェクトの MSAA・スクリーン空間 AA・TAA・3D の解像度の倍率などを SubViewport に写す。`seed(seed)`、`Engine.physics_ticks_per_second = fps`、`look_check_apply(params)`、プロパティの上書き、カメラ、の順に整えてから `frames` コマ進める。
4. **HDR。** `hdr = true` なら、同じ World3D を、トーンマップだけ線形にした環境のカメラで別の SubViewport（`use_hdr_2d`）にも描く。同じコマの線形の値を EXR と `.npy`（float16）に書く。`.npy` は GDScript から直接書くので、Python 側に EXR のライブラリは要らない。
5. **記録。** `meta.json` に Godot の版とハッシュ、描画方式とドライバ、GPU、OS、fps、種、カメラの位置、上書きしたプロパティ。`result.json` に設定のハッシュ（撮影点ごと）と git の commit・dirty。
6. **測定・比較・判定** は Python。比較は基準（同じ構図）なら画素ごと、参考画像なら分布だけ。

## 実測

条件: Windows 11、NVIDIA GeForce RTX 3080、Godot 4.7-stable（公式）、Vulkan、Forward+。デモのシーン（自前の手続きのシーンと CC0 の Poly Haven の素材）、1280×720、90 コマ（30 fps）、HDR あり。数値は `scripts/make_figures.py` が `docs/measurements.json` に書いたもの。

<p align="center"><img src="docs/images/demo_shots.png" alt="デモの 3 つの撮影点。昼の全景、昼の球の寄り、夕方の全景" width="960"></p>

<p align="center"><sub>承認したデモの撮影点（左から day_wide、day_spheres、dusk_wide）。地面・岩・金属と非金属の球・落とした球・回る輪。</sub></p>

### 再現性と時間

| 項目 | 結果 |
| --- | --- |
| 同じ設定で 2 回撮影（3 つの撮影点） | 全画素が一致 |
| 1 撮影点の時間（起動・90 コマ・HDR・書き出し） | 3.3〜3.8 秒 |
| 3 撮影点の `run` 全体（測定・比較・レポート込み） | 1 つずつ 16.6 秒、3 つ同時 10.9 秒 |
| HDR の `.npy` を sRGB にしたものと、線形のトーンマップで撮った PNG の差 | 平均 0.00098（0〜1） |

### 窓とフォーカス（`scripts/verify_offscreen.py`）

3 撮影点の撮影の間、20 ms ごとに前面の窓と Godot の窓を調べた。

| 起動のしかた | 監視の回数 | Godot の窓 | 前面の窓 |
| --- | --- | --- | --- |
| look-check の既定（最小化、`no_focus`） | 181 | 3 つとも最小化（-32000, -32000） | 一度も変わらず |
| 枠なし・`no_focus`・位置 (-30000, -30000)（試して捨てた） | — | 画面の (0, 0) に 64×64 で出た | Godot の窓が前面になった |
| `--window normal`（比較用） | 150 | 画面の中に出た | Godot の窓が前面になった |

Windows では、撮影の間だけタスクバーにボタンが出る。

### わざと崩した版の判定

デモのシーンに崩し方を 5 つ用意した（`--param break=...`）。どれも 3 撮影点すべてが不合格になった。表は落ちた規則と値。「基準」は承認済みの画像との比較（SSIM ≥ 0.995、区画の最小 ≥ 0.95、ΔE00 の 95 % 点 ≤ 2）。

| 崩し方 | day_wide | day_spheres | dusk_wide |
| --- | --- | --- | --- |
| 露出 ×2.6 | `luma.mean` 0.665、`contrast.rms` 0.079、基準（SSIM 0.934） | `luma.mean` 0.627、基準（0.921） | `luma.mean` 0.560、`clip.high` 0.0113、`white.cct_grayworld` 5677 K、基準（0.893） |
| 露出 ×0.4 | `luma.mean` 0.293、`contrast.rms` 0.070、基準（0.881） | `luma.mean` 0.273、`white.cast` 6.15、`sharpness` 1.47、基準（0.870） | `luma.mean` 0.273、`blocks.dark` 0.037、基準（0.856） |
| 太陽と環境光を橙に | `white.cct_grayworld` 4618 K、`white.cast` 12.1、基準（0.919） | `luma.mean` 0.364、`white.cast` 13.4、`sharpness` 1.15、基準（0.924） | 目標は合格（夕方はもともと暖色）、基準（0.986） |
| 3D 解像度 0.3 倍 | 目標は合格、基準（0.823、区画 0.523） | `sharpness.laplacian_var` 0.160、基準（0.884） | 目標は合格、基準（0.855、区画 0.373） |
| 岩を 1 つ動かす | 目標は合格、基準（SSIM 0.990、**区画 0.144**） | 目標は合格、基準（0.9925、区画 0.313） | 目標は合格、基準（0.9937、区画 0.503） |

<p align="center"><img src="docs/images/baseline_diff.png" alt="承認済みの基準、岩を 1 つ動かした今回、CIEDE2000 の差分のヒートマップ。SSIM 0.9901、32 px の区画の最小 0.14" width="960"></p>

<p align="center"><sub>岩を 1 つ動かした版。平均の SSIM は 0.9901 で、しきい値を 0.99 にしていたら通っていた。32 px の区画ごとの最小（0.14）で落ちる。</sub></p>

目標の範囲だけでは、ぼけと小物の移動は捕まらない撮影点がある（上の表の「目標は合格」）。目標（絵として成り立っているか）と基準（承認したときから変わっていないか）は両方要る。

### Linux の CI での撮影

GitHub Actions の `ubuntu-latest` で、`demo-capture` ジョブ（このリポジトリの composite action）が xvfb と Mesa llvmpipe（LLVM 22.1.2）の上で Godot 4.7 の Compatibility（OpenGL 3）を動かし、3 撮影点を撮って判定まで通した（run 49192508811）。

| 撮影点 | 撮影の時間 | 90 コマ進むまで | 判定（Forward+ 用の目標で） |
| --- | --- | --- | --- |
| day_wide | 45.8 秒 | 43.0 秒 | 不合格: `white.cast` 7.48 |
| day_spheres | 32.2 秒 | 31.0 秒 | 不合格: `luma.mean` 0.336、`blocks.dark` 0.0208 |
| dusk_wide | 40.0 秒 | 38.7 秒 | 不合格: `blocks.dark` 0.215 |

条件: 640×360、1 撮影点ずつ（`--jobs 1`）、制限時間 900 秒、HDR あり。ジョブ全体（apt、Godot の取得、素材の取得、撮影、artifact）は 2 分 31 秒。この profile の基準はまだないので比較は「new」、終了コードは 1（目標の不合格）で、ジョブは `fail-on: error`（撮影の失敗だけで落とす）なので成功になる。不合格の規則は、手元の Windows で Compatibility にしたとき（下）とほぼ同じ値だった。

最初の実行（1280×720、3 つ同時、制限時間 120 秒）は 3 撮影点とも時間切れで、Godot は起動し llvmpipe で描画を始めていた。進み具合を記録していなかったので、遅すぎたのか止まったのかはログから分からなかった。ランナーに 15 コマごとの進み具合をログに出す処理を足し、解像度と同時実行数を下げて通った（640×360 で 1 撮影点 30 秒台なので、4 倍の画素を 3 つ同時に 120 秒で終えるのは無理だったと見ている。推測）。

### 描画方式を変えると

同じデモを Compatibility（OpenGL 3）で撮ると、Forward+ 用に合わせた目標を 3 撮影点とも外れた。day_wide は `white.cast` 7.41（上限 6）、day_spheres は `luma.mean` 0.335 と `blocks.dark` 0.069、dusk_wide は `blocks.dark` 0.214。Compatibility には SSAO がなく、霧の見え方も違い、空が濃く、影が暗く写った。基準を profile ごとに分けているのはこのため。

### 目標の値の出所

昼 0.38〜0.50、夕方 0.30〜0.42 という平均輝度の目標と、「40 px の区画の平均が 0.08 未満の大きな面を作らない」という規則は、このツールの元になった 3D ゲームの PBR の絵作りで使っていたもの（同じ単位: sRGB の値に Rec.709 の重み）。そのプロジェクトの記録では、最初の PBR の絵は平均 0.283（中央値 0.24）で「夜に見える」と言われ、数値で目標を決めてからは寄りの絵が 0.38〜0.42、引きの絵が 0.35〜0.37 になった。デモの照明は、このツール自身で測りながら合わせた（最初は露出 1.0 / 1.35、霧の密度 0.012 で、昼 0.530・夕方 0.603、`contrast.rms` 0.080。露出 0.75 / 0.5、霧 0.004 で昼 0.469・夕方 0.406）。

## 設計の判断と試して捨てたもの

- **窓を画面外の座標に置く**（枠なし・`no_focus`・`initial_position` と `--position` を -30000）: Godot 4.7 は窓を画面の (0, 0) に戻し、窓が前面になった（上の表）。最小化して自分で描く方式にした。
- **`--headless`**: 描画のサーバーがダミーになり、絵が出ない。
- **ルートの窓をそのまま撮る**: 窓の大きさに引きずられる（元のプロジェクトでは、Movie Maker の `--resolution` を変えても書き出しが 1280×720 のままだった）。SubViewport に描いて大きさを固定した。SubViewport はプロジェクトの画質の設定を引き継がないので、ランナーが写す。
- **EXR を Python で読む**: OpenEXR などの依存が増える。ランナーが同じデータを `.npy` でも書く。
- **平均の SSIM だけ**: 小物 1 つの移動を見落とす（0.990）。区画の最小を足した。
- **輝度の単位**: 目標は sRGB の値に重みをかけた `luma`（見た目の明るさ、元のプロジェクトの単位）で書き、物理量としての線形の `lum` と `exposure.ev` も別に出す。
- **デモの素材を Godot に取り込む**: エディタを開くと、テクスチャの取り込みの設定（3D 用の圧縮の検出）が変わって絵が変わりうる。`demo/assets/` に `.gdignore` を置き、`Image.load_from_file` で読む。
- **提案の数値**: 露出の見積もりは sRGB の曲線だけから出す。トーンマップの形はシーンの環境ごとに違うので、厳密に逆算しない。何度か回す前提。

## 制限・既知の課題

- Linux の CI（llvmpipe）は CPU で描くので遅い（640×360 で 1 撮影点 32〜46 秒）。1280×720・3 つ同時・制限時間 120 秒では 3 撮影点とも時間切れになった。CI では解像度を下げ、1 つずつ撮る。CI の基準（`linux-gl_compatibility`）はまだ作っていないので、デモの CI は目標の範囲だけで判定している。
- 同じ機械・同じ版で同じ画像になることは確かめた。GPU・ドライバが違うと画素は変わるので、基準は profile ごとに作り、機械をまたぐなら許容差をゆるめる（`ssim` 0.98 程度から実測で決める）。
- 実時間（`Time.get_ticks_msec` など）で動くスクリプト、`use_fixed_seed` のない GPUParticles、時刻を読む乱数は、固定 fps でも毎回変わる。
- 最小化した窓に描く方式は Windows で確かめた。Linux のデスクトップ（ウィンドウマネージャあり）では確かめていない。
- 露出の提案（`suggest.exposure_ev`）は見積もり。色温度・コントラストなどは方向のヒントだけで、数値の提案はない。
- LPIPS（extra）のテストは `-m lpips` で分けてあり、ここでは実行していない。
- 参考画像（他のゲームのスクリーンショットなど）は同梱しない。`demo/refs/` は `.gitignore` に入れてある。参考画像との比較は分布の比較で、構図の違う絵どうしでは画素の比較はしない。
- 撮影の間だけ、利用者のプロジェクトに `override.cfg` とロックファイルを置く。look-check のプロセスを強制終了すると残るので、次の実行が片づける（自分の `.gitignore` に `override.cfg`、`override.cfg.look-check-backup`、`.look-check.lock` を足しておくとよい）。

## テスト

```bash
pip install -e ".[test]"
python -m pytest -q              # 39 件。合成画像で指標・比較・判定・基準・CLI（Godot 不要）
GODOT=/path/to/godot python -m pytest -q -m godot    # デモを 2 回撮ってビット単位で一致するか
python scripts/verify_offscreen.py                   # Windows: 撮影の間の窓と前面の窓を監視
```

合成画像のテスト: 既知の輝度（灰色、純緑）、1 段明るい露出、既知の白飛び・黒つぶれの割合、黒い区画の割合、色温度（中性の灰色が約 6500 K、暖色・寒色の偏り）、ぼかしで下がるシャープネス、SSIM（一定値どうしの式との一致、ずらすほど下がる、局所の変化が区画の最小に出る）、CIEDE2000（Sharma らの検証データ 5 組）、ヒストグラムの EMD、基準の承認と git の履歴、`override.cfg` の退避と古いロックの片づけ。

## ライセンス

MIT（[LICENSE](LICENSE)）。

| 使っているもの | 用途 | ライセンス |
| --- | --- | --- |
| NumPy | 計算 | BSD-3-Clause |
| Pillow | 画像の読み書き | MIT-CMU（HPND） |
| tomli（Python 3.10 だけ） | TOML | MIT |
| Godot Engine | 撮影 | MIT |
| matplotlib（図を作るときだけ） | README の図 | Matplotlib License（PSF 系） |
| lpips（extra） | LPIPS | BSD-2-Clause |
| PyTorch / torchvision（extra） | LPIPS の AlexNet | BSD-3-Clause。AlexNet の重みは初回に torchvision が取得する（ImageNet で学習したもの。ImageNet の利用条件に注意） |
| GitHub Actions: checkout、setup-python、cache、upload-artifact、github-script | CI | MIT |

デモの素材（リポジトリには入れず、`scripts/fetch_assets.py` で取得）はすべて [Poly Haven](https://polyhaven.com) の CC0: HDRI `kloofendal_48d_partly_cloudy_puresky`、`venice_sunset`、テクスチャ `coast_sand_rocks_02`、`rock_face_03`。`demo/baseline/` の画像はこのリポジトリのデモを撮ったもの。
