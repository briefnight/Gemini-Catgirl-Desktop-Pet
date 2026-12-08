# 基米奈（猫娘桌宠）素材生成指南与全套提示词 —— ChatGPT / Sora 专用版

> 本文件独立保存，不覆盖 Gemini 版提示词（`docs/素材生成提示词指南.md`）。
> 专门针对 **ChatGPT（GPT Image 原生生图）** 与 **Sora（图生视频 / Storyboard 首尾帧）** 的理解习惯编写：采用**结构化角色锁定 + 显式禁止项（防 Sora 擅自加电影运镜和地面阴影）+ 分秒时间轴控制**。
> 生成后的图片/视频同样放入 `assets/raw/`，双击根目录 [编译新素材.bat](../编译新素材.bat) 即可一键抠像、统一身高脚底锚点、补帧至 48/60fps 并编译成透明动态 WebP。

---

## 一、ChatGPT / Sora 专用避坑要点

1. **静态立绘与视频母版的背景区分**
   * **图标 / 头像**：直接用 ChatGPT 生成正方形图即可。
   * **视频首尾帧母版（`base_idle.png`、`base_drag_scruff.png`、`base_sleep.png`、`base_edge_peek.png`）**：虽然 ChatGPT 支持透明 PNG，但 **MP4 视频不支持透明通道**，因此用于喂给 Sora 做视频的母版图，**必须要求纯平亮绿幕背景（`#00FF00`）**，千万不要用纯白底（会和角色白色袖套、白裙边、白短袜冲突）。
2. **禁止 Sora 自动加“电影感”**
   * Sora 默认喜欢加轻微推拉镜头、景深模糊、体积光和地面投影，这些都会破坏桌面宠物抠像效果。
   * 下方所有视频提示词都已内置 **防运镜/防阴影硬约束**，粘贴时请完整保留末尾的 `[Technical Lock]` 段落。
3. **不对称特征硬锁定（每次出图一眼核对）**
   * **画面左侧眼睛** = 莓果粉紫色（magenta-pink）
   * **画面右侧眼睛** = 琥珀金黄色（amber-gold）
   * **大号四角星芒发饰 + 垂坠星链** = 仅在 **画面右侧丸子头**（角色左耳旁）
   * **深蓝细腿环** = 仅在 **画面左侧大腿**
   * 因此左右移动/追光标动作必须按左右分别生成，严禁简单水平镜像。

---

## 二、ChatGPT 会话开场“角色锁死指令”（建议置顶发一次）

打开一个新的 ChatGPT 对话，上传 `assets/reference/three_view.jpg`，先发送下面这段话，让它在整个对话里锁死画风与细节：

```text
请严格记住我上传的这张 Q 版猫娘三视图角色，接下来的生图任务全部基于这个同一角色制作 2D 桌宠精灵素材，严禁擅自更改服装、发色、头身比或左右对称关系：
1. 画风：日系二次元 Q 版 2.5 头身精致赛璐璐插画，干净深紫色细描线，柔和光泽上色，高清晰度 2D 游戏立绘质感。
2. 发型：紫蓝色渐变到梦幻粉紫色的长波浪卷发，头顶中央一缕向右上弯的呆毛，左右两侧各有一个编发丸子头，一对紫蓝渐变猫耳带浅粉内耳和白色蓬松耳毛。
3. 严格不对称细节（绝对不可镜像翻转）：
   - 观众视角左侧眼睛为莓果粉紫色，观众视角右侧眼睛为琥珀金黄色；
   - 仅在观众视角右侧丸子头斜上方佩戴大号紫粉金渐变四角星芒发饰与垂坠小星链；
   - 仅在观众视角左侧大腿系一根细深蓝腿环。
4. 服装与尾巴：深藏蓝露肩露腰星光短上衣、白色蓬松分体泡泡袖、深蓝配白蕾丝短裙带半透明星芒侧摆、白色蓬松短袜配深蓝蝴蝶结、紫蓝厚底小皮鞋；身后有一条紫蓝渐变粉紫的蓬松大猫尾。
5. 构图要求：所有单人立绘必须全身居中、1:1 正方形、四周留出约 12%-15% 安全边距不裁切任何发梢或尾巴，绝对不要加文字、水印或地面阴影。

明白后请回复“已锁定角色”，我们开始生成第一张基准图。
```

---

## 三、第 0 步：在 ChatGPT 中生成基准单人图、关键帧与图标

确认 ChatGPT 回复已锁定角色后，依次发送以下提示词并保存至 `assets/raw/`：

### 0-1. 基准正面站立图（保存为 `assets/raw/base_idle.png`）
```text
请严格按照刚才锁定的三视图角色，生成一张单独的正面站立全身 Q 版立绘（1:1 正方形）：
- 姿势：自然放松的正面待机站姿，双臂轻垂在身体两侧，双脚稳稳站在画面下方水平基准线上，面向镜头露出温柔可爱的微笑，蓬松大猫尾自然向右微弯。
- 严格核对细节：观众视角左眼莓果粉紫、右眼琥珀金黄；四角星芒大发饰只在观众视角右侧丸子头上；深蓝腿环只在观众视角左侧大腿上。
- 构图：1:1 正方形画幅，角色完整全身居中，头顶呆毛、两侧卷发、尾巴与鞋底距离四边均留出约 12%-15% 空白，不得裁切。
- 背景要求：完全均匀纯平的亮绿幕背景（HEX #00FF00），绝对不要任何阴影、地面投影、渐变光晕、星星背景或文字。
```

### 0-2. 应用与托盘图标（保存为 `assets/raw/app_icon.png`）
```text
基于同一位猫娘角色，生成一张 1:1 正方形软件图标（App Icon）：
- 构图：角色头部与肩膀大头特写，开心温柔微笑，放置在精致的圆形星空徽章内；背景为深午夜蓝到星云紫的柔和星空圆形底。
- 轮廓干净醒目，即使缩小到 32x32 的 Windows 任务栏图标也能一眼认出猫耳、异瞳（左粉紫、右琥珀金）和右侧发光四角星芒发饰。
- 无文字、无水印、无多余杂乱边框。
```

### 0-3. 客户端控制台聊天头像（保存为 `assets/raw/chat_avatar.png`）
```text
基于同一位猫娘角色，生成一张 1:1 正方形半身聊天头像：
- 姿势：角色微微歪头露出软萌治愈的微笑，双手轻抬靠近下巴做出可爱小猫手势。
- 严格保持异瞳方向（观众视角左粉紫、右琥珀金）与右侧四角星芒发饰。
- 背景为柔和梦幻的紫粉星空光斑虚化，画质清透细腻，无文字、无水印。
```

### 0-4. 三张特殊动作关键帧母版（喂给 Sora 做视频用，均要求 `#00FF00` 纯绿幕）

* **拎小猫后脖颈关键帧**（保存为 `assets/raw/base_drag_scruff.png`）：
```text
基于同一位猫娘角色（严格参考刚才的 base_idle 站立比例与画风），生成一张 1:1 纯绿幕（#00FF00）全身图：
- 姿势：像拎小猫后脖颈（命运的后颈肉）一样被隐形的力量从后颈领口轻轻提起来悬空挂在画面正中央（画面中不要画任何人类手掌，只需后颈衣领微微向上提拉）。
- 身体语言：肩膀微微内收垂坠，双臂乖乖蜷在胸前，双腿悬空并拢微微蜷曲，猫耳略微向后压平，异瞳（左粉紫、右琥珀金）水汪汪睁大露出呆萌委屈又乖巧的表情，小嘴微张成可爱的“o”形，蓬松猫尾自然向下垂落。
- 严格保持右侧四角星芒发饰、左侧大腿环与服装细节，全身四周留 15% 边距，纯平无阴影亮绿幕 #00FF00 背景。
```

* **隐藏动作：小猫奶凶哈气关键帧**（保存为 `assets/raw/base_hiss.png`，建议同时上传 `assets/reference/hiss_ref.png` 参考姿势）：
```text
基于同一位猫娘角色并参考上传的哈气姿势参考图，生成一张 1:1 纯绿幕（#00FF00）全身图：
- 姿势（经典小猫弓背哈气）：猫娘前身伏低贴近地面、头部压低、两只白色泡泡袖小手呈小猫爪姿势撑在地面两侧，后半身撅起抬高、深蓝星光短裙微微翘起，背后蓬松紫粉渐变大猫尾炸毛蓬大并高高竖起向头顶微弯。
- 表情（奶凶可爱）：猫耳略向两侧警觉炸开，眉头奶凶地微微皱起，异瞳（观众视角左眼莓果粉紫、右眼琥珀金黄）瞪大充满小猫气势，小嘴大大张开露出可爱的尖尖小虎牙，做出“哈！”的奶凶哈气神态，双颊带红晕。
- 构图与背景：严格保留右侧四角星芒大发饰与服装细节，整体位于画面中下方与地面基线对齐，四周留足 15% 纯绿幕安全边距，不要加漫画文字“哈！”和白描边贴纸框（纯角色本体即可），完全均匀纯平亮绿幕 #00FF00，零阴影。
```

* **趴地上睡觉关键帧**（保存为 `assets/raw/base_sleep.png`）：
```text
基于同一位猫娘角色（严格保持与 base_idle 完全一致的头身比、画风和地面高度），生成一张 1:1 纯绿幕（#00FF00）全身图：
- 姿势：像犯困的小猫一样舒舒服服趴蜷在画面下方水平地面线上睡午觉，小脸枕在叠起的白色泡泡袖手臂上，双眼安详闭起带着恬静睡颜微笑，猫耳放松，紫粉长卷发与蓬松猫尾温柔卷绕在身侧。
- 严格保持角色左侧（同设定侧）的四角星芒发饰与深蓝星光裙细节，整体位于画面中下方且不裁切，纯平无阴影亮绿幕 #00FF00 背景。
```

* **屏幕右侧贴边探头关键帧**（保存为 `assets/raw/base_edge_peek.png`）：
```text
基于同一位猫娘角色，生成一张 1:1 纯绿幕（#00FF00）精灵图：
- 姿势：猫娘躲在画面最右侧竖直边缘后面，只向左侧探出大半张可爱的小脸、猫耳、右侧四角星芒发饰和两只扒住右边缘的小手，像偷偷趴在电脑屏幕边上暗中观察主人，异瞳（左粉紫、右琥珀金）充满好奇地望向左侧，下方边缘露出一小截蓬松猫尾尖。
- 严格贴齐画面最右侧竖边，其余空白区域全部为纯平无阴影亮绿幕 #00FF00，无任何多余元素。
```

---

## 四、Sora 视频生成：全套 28 个动作分批提示词

> **Sora 使用铁律**：
> 1. 使用 Sora 的 **Image-to-Video / Storyboard**，上传对应母版图作为**第 1 帧**；标注“首尾锁 `base_idle`”的动作，强烈建议在 Storyboard 末尾帧也放同一张 `base_idle.png`，无缝衔接效果翻倍！
> 2. Sora 默认输出多为 16:9 或 1:1，**务必在 Sora 设置中选择 `1:1` 正方形画幅**，时长选 `4s` 或 `5s`。
> 3. 每条提示词末尾均已附带 Sora 专用技术锁（禁止运镜、禁止景深虚化、禁止地面阴影、锁定亮绿幕 `#00FF00`）。

### 通用 Sora 结尾技术锁（已内嵌到核心提示词中）
```text
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera pan/zoom/tilt/shake, zero depth-of-field blur, completely uniform flat chroma-key bright green background (#00FF00), zero floor cast shadow, zero lighting flicker, strictly preserve character proportions, heterochromia (viewer's left eye magenta-pink, viewer's right eye amber-gold), and four-pointed star hair ornament on viewer's right.
```

---

### 第 1 批：核心运转动作（6 个 —— 优先生成）

#### 1-1. `idle_01.mp4`（主待机循环 | 4s | 首尾锁 `base_idle.png`）
```text
Create a seamless 4-second 2D anime idle loop starting and ending on the exact pose of the input image.
0s-2s: The chibi catgirl breathes softly with gentle chest motion, blinks naturally once with sparkling heterochromia eyes, her purple cat ears give one playful tiny twitch, and her fluffy gradient cat tail sways gently to the right.
2s-4s: Her hair waves and dangling star chains settle softly while her tail sways smoothly back to the starting position; feet stay completely planted on the invisible floor line.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow, consistent lineart.
```

#### 1-2. `drag_scruff.mp4`（拎小猫后脖颈拖拽 | 4s | 首尾锁 `base_drag_scruff.png`）
```text
Create a seamless 4-second 2D anime loop starting and ending on base_drag_scruff.png, showing the chibi catgirl suspended gently by the scruff of her neck like a kitten (no visible hand).
0s-2s: Her dangling body sways softly left-to-right like a gentle pendulum, her little legs give a cute helpless wiggle in mid-air, her folded cat ears twitch shyly, and her eyes blink with an adorable flustered blush.
2s-4s: Her legs relax back together and her hanging fluffy cat tail sways smoothly back to center for a seamless loop.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero shadow.
```

#### 1-7. `secret_hiss.mp4`（隐藏彩蛋：小猫奶凶哈气 | 3.5~4s | 首尾锁 `base_idle.png`，中段贴近 `base_hiss.png`）
```text
Create a super cute 4-second 2D anime hidden reaction starting and ending on base_idle.png, hitting the exact crouched hissing pose of base_hiss.png in the middle.
0s-0.6s: Startled playfully, the chibi catgirl quickly drops her upper body low to the invisible floor, plants both little cat-paw hands on the ground, arches her back with her hips raised high, and puffs her fluffy gradient cat tail straight up.
0.6s-3.0s: In the adorable crouched kitten-hiss pose, she furrows her brows fiercely with wide sparkling heterochromia eyes (viewer's left magenta-pink, viewer's right amber-gold), opens her mouth wide showing tiny cute fangs in a feisty 'Hiss!' while her body and puffed-up tail tremble playfully with kitten energy and her cat ears flare slightly outward.
3.0s-4.0s: Her puffed fur relaxes, she hops gently upright, pats her skirt lightly, and settles smoothly back into base_idle.png.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow, no text overlays.
```

#### 1-3. `landing.mp4`（松手落地缓冲 | 2s~3s | 尾帧锁 `base_idle.png`）
```text
Create a crisp 2-second 2D anime landing animation ending cleanly on the exact pose of base_idle.png.
0s-0.6s: The chibi catgirl drops lightly from a short mid-air height onto the invisible floor line.
0.6s-1.2s: She bends her knees slightly in a cute elastic landing cushion; her twin buns, long wavy hair, white lace skirt ruffles, and fluffy cat tail bounce with soft follow-through.
1.2s-2s: She straightens up cheerfully and settles cleanly into the exact upright idle standing pose.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 1-4. `click_meow.mp4`（点击对你喵喵叫 | 4s | 首尾锁 `base_idle.png`）
```text
Create a lively 4-second 2D anime interactive clip starting and ending on the exact pose of base_idle.png.
0s-0.8s: The chibi catgirl perks up happily facing directly forward, raises both hands near her cheeks in adorable curled cat-paw gestures, and tilts her head playfully.
0.8s-2.8s: She opens her mouth in a cheerful happy 'Meow!' call, her purple cat ears perk and bounce, rosy blush brightens, two tiny glowing purple-and-gold musical notes and sparkles pop lightly near her cheek, and her fluffy tail curls upward happily.
2.8s-4s: She smiles softly and lowers both hands smoothly back to the exact upright idle pose.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 1-5. `work_pc.mp4`（用电脑工作 —— Antigravity / Codex 联动核心动作 | 5s | 首尾锁 `base_idle.png`）
```text
Create a 5-second 2D anime working-on-computer animation starting and ending on base_idle.png, structured in three clean phases so the middle typing section can loop seamlessly.
0s-0.9s (Enter): A cute compact dark-navy starlight mini laptop materializes in a soft sparkle floating comfortably at waist height in front of the chibi catgirl as she leans in eagerly with hands poised over the keys.
0.9s-4.0s (Steady Loop): She focuses intently with soft lavender screen glow reflecting in her heterochromia eyes, typing rhythmically and cheerfully on the mini laptop with both little hands while tiny golden-purple star sparkles drift upward above the laptop; her cat ears twitch thoughtfully and her fluffy tail sways steadily. Keep the laptop position rock-steady during this phase.
4.0s-5.0s (Exit): She gives a satisfied little nod, the mini laptop dissolves gently into tiny sparkles, and she smoothly returns to the exact upright standing pose of base_idle.png.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 1-6. `complete.mp4`（任务完成庆祝提醒 | 4s | 首尾锁 `base_idle.png`）
```text
Create a joyful 4-second 2D anime celebration animation starting and ending on the exact pose of base_idle.png.
0s-0.8s: The chibi catgirl crouches slightly and makes a cute excited little hop upward, raising both arms high in a cheerful victory pose.
0.8s-2.8s: Her heterochromia eyes sparkle with a big happy smile, glowing pastel-pink and golden four-pointed star sparkles burst gently around her, her cat ears perk high, and her fluffy cat tail wags happily.
2.8s-4.0s: She lands softly and lowers her arms smoothly back into the exact upright idle pose.
[Technical Lock] 2D anime game sprite animation, static locked-off tripod camera, zero camera movement, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

---

### 第 2 批：猫咪习性闲置行为池（8 个 —— 趴睡 / 搔痒 / 舔爪 / 追光标）

#### 2-1. 趴地上睡觉三段（`idle_sleep_enter.mp4` / `idle_sleep_loop.mp4` / `idle_sleep_wake.mp4`）
* **`idle_sleep_enter.mp4`（3s | 首帧 `base_idle.png`，尾帧 `base_sleep.png`）**：
```text
Smooth 3-second 2D anime transition from base_idle.png to base_sleep.png.
0s-1s: The chibi catgirl yawns sleepily and rubs one eye with a tiny paw hand.
1s-3s: She gently kneels down and curls snugly onto the invisible floor line, resting her cheek on her folded white sleeves and closing her eyes peacefully to fall asleep in the exact pose of base_sleep.png.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```
* **`idle_sleep_loop.mp4`（4s | 首尾锁 `base_sleep.png`）**：
```text
Seamless 4-second 2D anime sleeping loop starting and ending on base_sleep.png.
The curled-up chibi catgirl breathes slowly and peacefully with gentle back rise-and-fall, one purple cat ear twitches once softly in her dream, her curled tail tip wiggles gently, and small pastel-lavender 'Zzz' letters float slowly upward and fade.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```
* **`idle_sleep_wake.mp4`（3s | 首帧 `base_sleep.png`，尾帧 `base_idle.png`）**：
```text
Smooth 3-second 2D anime waking animation from base_sleep.png to base_idle.png.
0s-1s: The sleeping chibi catgirl's ears perk up and she blinks her heterochromia eyes awake.
1s-3s: She pushes herself up with a cute small kitten stretch, smooths her skirt lightly, and stands smoothly into the exact upright idle pose of base_idle.png.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 2-2. `idle_scratch.mp4`（像猫一样搔痒 | 4s | 首尾锁 `base_idle.png`）
```text
Create a cute 4-second 2D anime cat-scratching clip starting and ending on base_idle.png.
0s-0.8s: The chibi catgirl tilts her head gently to one side, flattens that cat ear softly, and lifts a curled cat-paw hand up near her ear.
0.8s-3.0s: She scratches gently behind her purple cat ear and cheek just like a cozy kitten scratching an itch, squinting one eye contentedly while her fluffy cat tail curls happily.
3.0s-4.0s: She lowers her hand, perks her ear back up, and returns smoothly to base_idle.png.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 2-3. `idle_lick_paw.mp4`（像猫一样舔爪子洗脸 | 4s | 首尾锁 `base_idle.png`）
```text
Create an adorable 4-second 2D anime cat-grooming animation starting and ending on base_idle.png.
0s-0.8s: The chibi catgirl brings one curled cat-paw hand up to her mouth with a sweet relaxed smile.
0.8s-3.0s: She gives the back of her paw two quick cute kitten licks with half-closed happy eyes, then gently rubs her rosy cheek and side bangs with that paw like a cat washing its face while her ears wiggle contentedly.
3.0s-4.0s: She lowers her hand smoothly back into the exact pose of base_idle.png.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 2-4. `chase_left.mp4` & `chase_right.mp4`（追鼠标光标疾跑 | 各 4s | 严格区分左右不对称！）
* **`chase_left.mp4`（面向左疾跑，露出琥珀金眼 + 星芒发饰）**：
```text
Create a seamless 4-second 2D anime running-in-place chase cycle of the chibi catgirl facing viewer's LEFT (3/4 left profile, referencing the SIDE view of the turnaround sheet).
Strict asymmetry: her warm amber-gold eye and the large glowing four-pointed star hair ornament on her left bun are clearly visible on the side facing the camera.
She leans forward eagerly like a kitten chasing a laser dot, eyes bright and focused left, both curled cat-paw hands reaching playfully forward, legs taking lively quick chibi running steps in place on the invisible floor line, long purple-pink wavy hair and fluffy tail streaming behind her to the right.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```
* **`chase_right.mp4`（面向右疾跑，露出莓果粉眼）**：
```text
Create a seamless 4-second 2D anime running-in-place chase cycle of the chibi catgirl facing viewer's RIGHT (3/4 right profile).
Strict asymmetry: her bright magenta-pink eye is clearly visible on the side facing the camera, and the thin navy leg strap is on her foreground right thigh; the large star hair ornament sits on her far-side bun.
She leans forward eagerly like a kitten chasing a laser dot, eyes bright and focused right, both curled cat-paw hands reaching playfully forward, legs taking lively quick chibi running steps in place on the invisible floor line, long purple-pink wavy hair and fluffy tail streaming behind her to the left.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

#### 2-5. `chase_pounce.mp4`（追上光标轻扑扒拉 | 3s | 首尾锁 `base_idle.png`）
```text
Create a playful 3-second 2D anime kitten pounce animation starting and ending on base_idle.png.
0s-0.7s: The chibi catgirl crouches slightly with alert perked ears and wiggling tail.
0.7s-2.2s: She makes a tiny cute hop forward while batting playfully twice in the air with both curled cat paws (as if tapping a floating cursor), giggling happily with sparkling heterochromia eyes.
2.2s-3.0s: She hops smoothly back into the exact upright idle pose of base_idle.png.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```

---

### 第 3 批：桌面自主移动与贴边探头（5 个）

* **`move_walk_left.mp4`（4s，3/4 左侧面散步）**：
```text
Seamless 4-second 2D anime walking-in-place loop of the chibi catgirl facing viewer's LEFT (3/4 left profile).
Strict asymmetry: warm amber-gold eye and large glowing four-pointed star hair ornament on her left bun are clearly visible facing camera.
She walks leisurely with small graceful chibi steps on the invisible floor line, gentle vertical bob, arms swinging lightly, wavy purple-pink hair and fluffy gradient tail swaying naturally behind her.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```
* **`move_walk_right.mp4`（4s，3/4 右侧面散步）**：
```text
Seamless 4-second 2D anime walking-in-place loop of the chibi catgirl facing viewer's RIGHT (3/4 right profile).
Strict asymmetry: bright magenta-pink eye clearly visible facing camera, thin navy thigh strap on foreground right leg, star ornament on far-side bun.
She walks leisurely with small graceful chibi steps on the invisible floor line, gentle vertical bob, arms swinging lightly, wavy purple-pink hair and fluffy gradient tail swaying naturally behind her.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero floor shadow.
```
* **`move_run_left.mp4` / `move_run_right.mp4`（各 4s，左右小跑）**：将上面对应方向提示词中的 `walks leisurely with small graceful chibi steps` 替换为 `jogs cheerfully with brisk bouncy chibi steps, arms bent playfully at her sides, ears bouncing and fluffy tail floating lively`。
* **`edge_peek.mp4`（4s | 首尾锁 `base_edge_peek.png`）**：
```text
Seamless 4-second 2D anime peeking loop starting and ending on base_edge_peek.png.
The chibi catgirl peeks slightly further out from the right vertical edge toward the left, blinks curiously with her heterochromia eyes, twitches her purple cat ear once, wiggles her tiny fingers gripping the edge, and gently ducks slightly back in a playful shy rhythm.
[Technical Lock] Static locked-off tripod camera, uniform flat chroma-key green (#00FF00), zero shadow.
```

---

### 第 4 批：细分工作状态与情绪互动（10 个 —— 均首尾锁 `base_idle.png`，4s，末尾追加 `[Technical Lock]`）

1. **`work_receive.mp4`（竖耳接单）**：`0s-1s: Cat ears perk straight up with an alert golden sparkle; 1s-3s: she nods briskly with a determined cute smile and gives a tiny energetic fist-pump; 3s-4s: settles smoothly back to base_idle.png.`
2. **`work_think.mp4`（深度思考，可中段循环）**：`0s-0.8s: Tilts head and rests one finger gently on her chin; 0.8s-3.2s: looks thoughtfully upward as her star hair ornament glows softly and tiny starlight dots orbit gently above her head, tail swaying slowly; 3.2s-4s: returns cleanly to base_idle.png.`
3. **`work_read.mp4`（查阅悬浮光屏，可中段循环）**：`0s-0.8s: A translucent glowing lavender holographic screen fades in floating before her; 0.8s-3.2s: her heterochromia eyes scan left and right intently as she gently scrolls the hologram with one finger; 3.2s-4s: hologram dissolves into sparkles and she returns to base_idle.png.`
4. **`work_debug.mp4`（排查报错，可中段循环）**：`0s-0.8s: Furrows brows with a serious cute detective look and leans slightly forward; 0.8s-3.2s: squints closely with a small floating lavender question mark popping beside her ear while tapping her chin; 3.2s-4s: relaxes smoothly back to base_idle.png.`
5. **`work_reply.mp4`（开心讲解回复，可中段循环）**：`0s-0.8s: Brightens up and raises hands expressively; 0.8s-3.2s: gestures cheerfully with both hands while speaking softly with animated cute mouth movement and bouncing ears; 3.2s-4s: settles smoothly back to base_idle.png.`
6. **`click_pet.mp4`（摸头贴贴蹭蹭）**：`0s-0.8s: Closes eyes in a blissful smile and leans head slightly upward; 0.8s-3.0s: nuzzles gently side-to-side enjoying imaginary headpats, rosy blush deepens, tiny pink hearts float briefly upward, ears fold softly in comfort; 3.0s-4.0s: returns sweetly to base_idle.png.`
7. **`mood_proud.mp4`（得意叉腰）**：`0s-0.8s: Places both hands proudly on her hips and puffs chest slightly; 0.8s-3.0s: flashes a smug playful grin winking her amber-gold eye with a twinkling star shine near her shoulder and tail held high; 3.0s-4.0s: returns to base_idle.png.`
8. **`mood_tsundere.mp4`（鼓脸傲娇）**：`0s-0.8s: Puffs rosy cheeks, crosses arms lightly, turns head slightly aside; 0.8s-3.0s: gives a cute shy 'hmph!' expression then glances sneakily back toward the viewer; 3.0s-4.0s: relaxes back to base_idle.png.`
9. **`mood_angry.mp4`（小生气炸毛）**：`0s-0.8s: Flattens cat ears back and puffs cheeks in cute kitten annoyance; 0.8s-3.0s: stomps one little foot lightly with a pouty frown as a tiny white anime steam puff rises near her head; 3.0s-4.0s: calms down back to base_idle.png.`
10. **`mood_idea.mp4`（灵光一闪）**：`0s-0.8s: Heterochromia eyes widen brightly in excitement as she raises one index finger upward; 0.8s-3.0s: a glowing golden four-pointed star lightbulb flashes above her head with perked ears and an excited 'Aha!' smile; 3.0s-4.0s: returns cleanly to base_idle.png.`

---

## 五、生成完成后一键编译

把从 ChatGPT / Sora 下载的图片与 MP4 按上述文件名放进 `assets\raw\`，双击根目录 **[编译新素材.bat](../编译新素材.bat)**，然后在桌宠控制台点击「⚙️ 设定中心 → 🔄 热重载动作包」即可立即生效。
