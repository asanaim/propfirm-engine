import { ListItemIcon, ListItemText, MenuItem } from "@mui/material";
import { forwardRef } from "react";
import { Logout, UserMenu, useUserMenu } from "react-admin";
import { Link } from "react-router-dom";
import { ICONS, SIZE, STROKE } from "./icons";

// apart from the profile page (StaffProfile.tsx), which loads when opened:
// the layout needs only this menu in the first download

const ProfileItem = forwardRef<HTMLAnchorElement>(function ProfileItem(props, ref) {
  const menu = useUserMenu();
  return (
    <MenuItem ref={ref} component={Link} to="/profile" onClick={() => menu?.onClose()} {...props}>
      <ListItemIcon>
        <ICONS.traders size={SIZE} strokeWidth={STROKE} aria-hidden="true" />
      </ListItemIcon>
      <ListItemText>Profile</ListItemText>
    </MenuItem>
  );
});

/** The account button's menu: Profile, then sign out. */
export function StaffUserMenu() {
  return (
    <UserMenu>
      <ProfileItem />
      <Logout />
    </UserMenu>
  );
}
