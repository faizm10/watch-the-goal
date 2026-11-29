# Auto-director

The director turns a clip the detector already found into a short edit: slow
motion through the finish, a freeze frame, a zoom that punches in and comes
back out, and a line of text when you tagged the moment. It does not find
moments, and it does not change any detection threshold.

Code: [`watch_the_goal/director.py`](../watch_the_goal/director.py) builds the
plan. [`export.py`](../watch_the_goal/export.py) renders it. The preview uses
the same times on the composition canvas. Style **None** does not render a
plan, so export follows the same path it did before styles existed.

## What drives each effect

| Effect | Evidence | If that evidence is missing |
| --- | --- | --- |
| Slow motion | The clip's anchor (the finish). 1× until about 1.5 s before it, then 0.5× through the anchor and about 0.5 s after, then 1× again. | No speed change. |
| Freeze | The same anchor. Hype holds 0.5 s, cinematic 0.8 s. | No freeze. |
| Zoom | The anchor, plus a goal box. The box named in the clip's reasons ("left goal", "right goal") wins; if there is only one box, that one; otherwise the centre of the frame. Scale stays between 1× and 1.6×, eases in over about 0.4 s and eases out after the freeze. | Zoom the centre. Still a short punch, not a follow. |
| Text | Your tag on that clip (goal, save, near miss, chance, tackle) and, when the recording is trimmed to the match, the match minute. Example: `GOAL · 47'`. At most 60 characters. | No title. "Not a highlight" is not a title. |

A phone or tripod under 50 fps caps the slow section at 1 second. A long
0.5× stretch on 30 fps footage looks choppy. 60 fps footage keeps the full
window.

Every effect stores a sentence such as "slow-mo on the finish at 47:12".
There is no confidence score.

The zoom is a punch-in around one point. It does not pan with play. A
portrait crop that followed the action was tried and dropped; see
[DETECTION.md](DETECTION.md) §7.

## Your edits

Slow, hold, zoom and the title start unchecked. Check the ones you want.
Turning an effect on or off, or changing it, sets `edited` on that effect. The
next rebuild copies those effects back and only regenerates the rest.
That does not mark the clip as trimmed. A clip with an edited effect is
kept when the recording is analysed again.

Tagging a clip, removing a tag, or analysing the recording again rewrites
the effects you have not edited. The title appears as soon as you tag the
moment. You do not have to change the style to see it.

Style lives next to the recap template (`none`, `cinematic`, `hype`).
The template still adds the opening title, scoreboard, captions and fades.
The style adds the picture treatment. Both can be on.

## Length

Slow motion makes that span take longer. A freeze adds its hold. Zoom and
text do not. `output_duration` is what the reel meter and the export use,
so "about 60 seconds" counts the rendered reel. The timeline stays in
source time.

If rendering a plan fails, that clip exports as plain footage and the
export continues.

The freeze is silence. Each played piece fades for a few milliseconds at
its edges so a speed change does not click. The reel row shows the source
length and the rendered length when they differ. A clip with no finish
says that it plays straight through.

The preview uses the same title plate as the export (`kind=kinetic` on
`GET /api/artwork`). The hold and the zoom out after it follow the clock,
so the preview does not skip ahead of the finish.
