# Routine Rebels user-story checklist

Open [Routine Rebels](http://127.0.0.1:5001/) and sign in. Use two test
accounts in separate browser profiles or a regular and a private window for
the social stories. The app signs a new account in after registration.

| Story | What to verify in the app |
| --- | --- |
| US-01 Create a Habit | Enter a name, an intention or goal, and a category. Save and find the new card in All habits. |
| US-02 Add a Habit Schedule | Open Edit habit and save weekdays. Check the saved schedule on the card. |
| US-03 Set Habit Frequency | Choose Daily, Weekly, or Monthly during creation or editing and check the corresponding progress period. |
| US-04 Add a Reminder | Under Edit habit, save a reminder time and check the time on the card. Reminders are in-app settings. |
| US-05 Create a Custom Category | Add a category, then check that it appears in the create, edit, and filter controls. |
| US-06 Assign a Habit to a Category | Select a category in the create or edit form. Check the category shown on the card. |
| US-07 Add a Weekly Grace Day | Enable grace on a daily habit. With a single missed scheduled day between check-ins in the same week, the streak continues. |
| US-08 Record Habit Completion | Select Mark complete. The card switches to Completed today. |
| US-09 Prevent Duplicate Completions | Submit today's date again with Back-fill. History still has one check-in for that habit on that date. |
| US-10 Back-Fill a Missed Check-In | Choose a past scheduled date and submit it. The date appears in history. |
| US-11 View Current Habits | Open All habits and check that it lists the signed-in account's habits and their details. |
| US-12 View Today's Habits | Open Today. Habits scheduled for other weekdays disappear. |
| US-13 View Daily Progress | Check the completed and due counts, then mark a due habit complete and confirm the counts and percentage update. |
| US-14 View Current Streak | Record consecutive scheduled check-ins. The card shows the resulting streak in days, weeks, or months according to frequency. |
| US-15 View Habit Progress | Complete a check-in in the current frequency period and confirm the card shows 100% for that period. |
| US-16 View Completion History | Open Completion history and apply an inclusive date range. Compare the dates to your recorded check-ins. |
| US-17 View 30-Day Habit Calendar | Open View 30-day calendar and check completed, missed, scheduled, and unscheduled days. |
| US-18 Filter Habits by Category | Choose a category and select Apply. Confirm the selection is preserved when switching between Today and All habits. |
| US-19 View Weekly Summary | Check the scheduled and completed totals, then switch to Previous week and back. |
| US-20 Edit a Habit | Change a habit's name, goal, or frequency and check the updated card. |
| US-21 Change a Habit Schedule | Change the weekdays and check that Today uses the new schedule. |
| US-22 | No distinct US-22 is visible in the supplied screenshots or identified in repository history. Changing a reminder time was tested through Edit habit. |
| US-23 Turn Off a Reminder | Select Turn off reminder and check that the active time disappears. Select Turn reminder back on to restore it. |
| US-24 Edit a Habit Without Losing History | Record a check-in, edit the habit and schedule, then confirm the original date is still in history. |
| US-25 Remove an Incorrect Completion | Select one recorded date and remove it. Check that other completion dates remain. |
| US-26 Delete a Habit | Open Delete habit, try Cancel, then confirm deletion. Check that the habit is gone. |
| US-27 Create an Account | Register and verify that the dashboard opens with Log out visible. Covers KAN-25 and KAN-30, which both show this title. |
| US-28 Log In | Log out, sign in with valid credentials, and check that the correct account's data loads. |
| US-29 Log Out | Log out and confirm the tracker requires sign-in again. |
| US-30 Search for Users | Use Find people. An exact username can find a private account. A partial username can find a public account. |
| US-31 Send a Friend Request | Find a second account and select Send friend request. Check that it appears in the second account's inbox. |
| US-32 Accept or Decline a Friend Request | Accept a request and verify the friend appears. Use another account for a decline and confirm that no friendship is created. |
| US-33 Remove a Friend | Open the friend from Your friends and select Remove friend. Verify that the friendship and corresponding habit shares are removed. |
| US-34 Control Profile Privacy | Switch among Private, Friends only, and Public. Check what another browser can see. |
| US-35 View a Friend's Progress | Set that friend's visibility to Friends only or Public, and open their profile from Your friends. |
| US-36 Create a Shared Habit | In Shared habits, select an accepted friend and create a habit. Check that it appears for both accounts. |
| US-37 View Shared Habit Progress | Open View progress and check in. Record a check-in from each account and confirm the participant and joint totals. |
| US-38 View Friends Leaderboard | Open Leaderboard. Compare the 7- and 30-day windows and switch between completion rate and completed check-ins. |
| US-39 Earn Badges | Open Badges. Check that milestones at 1, 7, and 30 recorded check-ins update from the account's saved history. These thresholds were chosen because the screenshot supplies a title only. |
| US-40 Change Application Theme | Save Dark in Theme, then sign out and back in. Confirm the saved theme returns. |
