"""
Views sociais divididas por subdomínio (ADR-N2).
"""

from .circle import (
    CloseFriendsCandidatesView,
    CloseFriendsListView,
    CloseFriendsView,
)
from .follows import (
    FollowRequestAcceptView,
    FollowRequestListView,
    FollowRequestRejectView,
    FollowSuggestionsView,
    FollowView,
    ProfileFollowersView,
    ProfileFollowingView,
)
from .profiles import (
    ProfileDetailView,
    ProfileHighlightDetailView,
    ProfileHighlightListCreateView,
    ProfileLikesView,
    ProfileMediaView,
)
from .relationships import (
    BlockedUsersListView,
    BlockView,
    MutedUsersListView,
    MuteView,
)

__all__ = [
    "BlockView",
    "BlockedUsersListView",
    "CloseFriendsCandidatesView",
    "CloseFriendsListView",
    "CloseFriendsView",
    "FollowRequestAcceptView",
    "FollowRequestListView",
    "FollowRequestRejectView",
    "FollowSuggestionsView",
    "FollowView",
    "MuteView",
    "MutedUsersListView",
    "ProfileDetailView",
    "ProfileFollowersView",
    "ProfileFollowingView",
    "ProfileHighlightDetailView",
    "ProfileHighlightListCreateView",
    "ProfileLikesView",
    "ProfileMediaView",
]
