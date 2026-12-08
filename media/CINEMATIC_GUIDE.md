# A45 S cinematic video: kit, software, settings

How to shoot and edit a moody car film in a forest.

## Software (all you need)
| Job | Tool | Cost |
|---|---|---|
| Edit, colour grade, sound, export | **DaVinci Resolve** (blackmagicdesign.com) | Free. Studio is a one-off paid upgrade |
| Remove plates from video | Resolve Studio: **Magic Mask**, or a **Planar Tracker** plus a blank plate | Studio |
| Remove plates from stills | Done already: `media/photos_noplate/` | — |
| Licensed music and SFX | Artlist or Epidemic Sound (needed for YouTube, avoids copyright claims) | Subscription |
| Film grain and halation | Resolve Studio **Film Look Creator** | Studio |

You don't need any GitHub repos for the video. Resolve covers everything. The one repo-based tool I used was the LaMa inpainting model, for the plate removal on the stills.

## Camera kit
- **Phone or camera:** 4K, 24 fps, Log or Pro video mode if your phone has one.
- **ND filter (variable, 2–5 stops):** keeps the shutter at 1/50 so motion blur looks like film. Cheap, and makes the biggest difference.
- **Gimbal:** DJI Osmo Mobile for a phone, or DJI RS series for a camera.
- **Drone (forest aerials and car-follow shots):** DJI Mini class. Under 250 g means fewer UK rules, but you still need the CAA Flyer ID and Operator ID.
- **Optional:** a car mount or suction rig for rolling shots, and a CPL filter to kill reflections on the paint.

## Shooting the forest look
1. **Light:** shoot on an overcast day, or at golden hour, or in mist or after rain. Wet tarmac and fog do most of the work.
2. **Settings:** 4K/24p, shutter 1/50, ISO as low as possible, white balance locked (about 5600K), focus locked.
3. **Shot list:**
   - Drone pull-back through the trees, revealing the car
   - Low tracking shot along the side
   - Slow push-in on the grille
   - Wheel and red caliper close-ups
   - Headlight start-up
   - Exhaust in the cold air
   - Driver-door decal
   - Rolling shots from a second car
   - Drone top-down follow
4. **Cover:** shoot every shot 3 times. Hold each shot 8–10 seconds.
5. **Sound:** record engine start, revs and drive-by audio separately, then layer it in during the edit.

## Edit recipe in Resolve
1. **Timeline:** 3840x2160, 24 fps.
2. **Pacing:** cut to the beat of the music. Slow shots in the intro, fast cuts on the drop.
3. **Colour (Color page), in this node order:**
   1. Colour Space Transform (Log to Rec.709)
   2. Exposure and balance
   3. Push the greens toward teal and pull their saturation down
   4. Keep the blue paint rich: use a Qualifier on the car, add a touch of saturation
   5. Lift the shadows slightly
   6. Film Look Creator (grain and halation)
4. **Look:** add 2.39:1 black bars for the widescreen cinema look.
5. **Sound (Fairlight page):** music around −14 LUFS overall. Duck the music under the engine hits. Add wind and forest ambience.
6. **Export:** YouTube preset, H.265, 4K. Upload in 4K so YouTube streams it at a higher quality.

## Plates in video
- **Free version of Resolve:** use a tracked blur. On the Color page, draw a window over the plate, track it, and add a Blur node.
- **Studio:** for a clean result, track a blank or custom plate over the real one with the Planar Tracker in Fusion.
