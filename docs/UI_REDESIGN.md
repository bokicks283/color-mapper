# ColorMapper UI Design

**GOAL: Update the ColorMapper UI Design to match the given figma design [Design Link](https://www.figma.com/design/5lHEoctfL2FuHrpXWURDaj/Personal?node-id=4121-1115&t=gt4IOaOd3ElE7BhB-1). The figma design is not a fully finish product, but more of a rough concept. Anything that isn't explicitly drawn out in the design doesn't mean it cant or wont be in the ui. If it is missing from the design, add it into the design yourself, while trying to match the style and standards set by this design. All colors used in the design showing texture output and current values are just examples.**

## Features
**All current features should stay unless explicitly mentioned otherwise.**

- Zoom in and out current image in viewer with mouse scroll wheel.
- Pan around current image with middle mouse button click and drag or Shift + Left mb drag.
- Loosely follows Goolge's Material UI design standard.
- Instead of 3 separate static viewports use 1 viewports with multiple tabs, with the option to split the viewport into equal pieces depending on which tabs are enabled.
- Tab buttons from figma design are toggles, When more than one is active viewport splits evenly to show both.
- Each Tab gets contextual options on the top left of the viewport (Shown in figma). For example, when the original image tab is selected context options are Import And Ignore Alpha. Under Color Map Tab the context options could be Number of channels, Auto Assign Button, Ignore Alpha, and Detail slider.
- Allow changing the color of a channel. Shift clicking will now copy the hex there. Normal clicking should now open a color picker window. This is so we can view how the texture would look with different colors.
- Allow Color shifts across all channels Ex, make all output channel colors more red.
- Add new update button tool bar button option. Id like it to be able to update its self like a full released app.
- All intractable buttons should be black, and there highlight/selected/hover states should be white
- Channels (Used to be called slots) should now show on a panel left of the viewport instead of below. This panel is vertically scrollable, its member colors of each channel (The color circles along the bottom of each channel badge) is horizontally scrollable.
- To thr right of each channel badge is a badge with the channels current output color. When the user left clicks on it a color picker should show to allow you to change the color for seeing what the texture looks like with different pallets. Shift left click should copy the color hex to the users clipboard
- Add preferences to the app to configure small things like theme and font size and other readability options such as ui element size Zoom.
- We also need export options/config. i think project file info should be under a save project option, not the export option. Then id like a way to configure what we want to export and default to just exporting the color map.
- A editor option to adjust the current textures alpha channel that can be viewed in viewport (when ignore alpha is off) and effects the exported map.
- When a user clicks on a channel to highlight it, it should highlight the pixels in the original image view.
## Tweaks

- Currently when opening the exe, a additional terminal window opens with the program. If you close the terminal window the program exits. Ideally only the program window would open.
- Change Auto Group button name to Auto Assign.
- Currently channels are referred to as both slots and groups, They should always be referred to as channels.
  EX: Groups [0-8] -> Channels [0-8]
  EX: Slot [White-Black] -> Channel [White-Black]
- When setting the ignore alpha toggle the display of the original image should also show fully opaque. 
- Make the value step for the detail slider .1 and range from 0-2 instead of 0-4 Can keep range if it would mess with current algorithm.
- Make the status tex thats below the viewport in the current app on the bottom of the widow with a bit bigger text.
