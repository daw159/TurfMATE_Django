from accounts.models import User
from core import operations_views
from core.permissions import role_required


owner_required = role_required(User.Role.OWNER)
bookings = owner_required(operations_views.bookings)
detail = owner_required(operations_views.detail)
status = owner_required(operations_views.status)
manual = owner_required(operations_views.manual)
manual_quote = owner_required(operations_views.manual_quote)
