# samples/

Drop test videos here (MP4/AVI) and run the app on them:

    VIDEO_SOURCE=samples/lunch.mp4 WAIT_ALERT_SEC=30 CLEAN_ALERT_SEC=20 ./run_simulator.sh      # Linux/macOS
    set VIDEO_SOURCE=samples\lunch.mp4 && run_simulator.bat              # Windows

Then open the Zone Editor (Settings tab) to draw the 6 table polygons on a frame of this video.
Video files are git-ignored.

`pedestrian_test.avi` is OpenCV's public pedestrian test clip (real street footage, NOT a restaurant). Use it only to check that
detection/tracking/zones work end to end:  `./run_real.sh samples/pedestrian_test.avi`

Real food-court check (Pexels license, video is not committed):

    bash backend/scripts/fetch_foodcourt_clip.sh
    cd backend && python scripts/analyze_video.py ../samples/pexels_foodcourt_a.mp4 \
      --zones config/foodcourt_zones.json --truth config/foodcourt_truth.csv \
      --model yolov8s.pt --grace 2

Source: https://www.pexels.com/video/bustling-indoor-food-court-with-diverse-crowd-34783543/

Calm high-corner restaurant clip used for the sales demo (video is not committed):

    bash backend/scripts/fetch_cafe_demo_clip.sh
    ZONES_FILE=backend/config/mixkit_cafe_zones.json ANCHOR=foot YOLO_MODEL=yolov8s.pt \
      WAIT_ALERT_SEC=22 CLEAN_ALERT_SEC=6 CLEAN_CONFIRM_SEC=40 ./run_real.sh samples/mixkit_restaurant_roof.mp4

ANCHOR=foot because this camera looks down the room from a high corner, not straight down.
On this angle a seated guest's box ends below the table, so each zone covers the chairs
as well as the table top. Staff colour was not calibrated: guests and staff both wear dark clothes.

No openly licensed Indian restaurant, dhaba, or chai-shop clip was found with a fixed
high-corner view of 5-6 tables. Indian clips on Pexels are short street or close-up shots,
not a ceiling camera over a calm floor. This Mixkit clip is the closest practical licensed
small-restaurant overhead view: about 4 tables, calm floor, guests sitting, arriving and
leaving, staff moving through the room. It is not Indian footage.

Source: https://mixkit.co/free-stock-video/customers-in-a-minimalist-style-restaurant-4385/
License: Mixkit Stock Video Free License (commercial use allowed).
The clip is 15 seconds and the app loops it.

