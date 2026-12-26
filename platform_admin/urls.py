from django.urls import path

from . import blog_views
from .gym_accounts import gym_account, payout_receipt, weekly_payouts
from . import views
from . import crud_views
from . import owner_views
from . import landing_views as lv
from . import coach_plans
from . import gym_owner_terms
from . import collection_tools, history_views, sport_unit_views

app_name = "platform_admin"

urlpatterns = [
    path("bulk/<str:resource>/", collection_tools.bulk_action, name="bulk_action"),
    path("history/payments/", history_views.history_list, {"resource":"payments"}, name="history_payments"),
    path("history/visits/", history_views.history_list, {"resource":"visits"}, name="history_visits"),
    path("history/payouts/", history_views.history_list, {"resource":"payouts"}, name="history_payouts"),
    path("history/settlements/", history_views.history_list, {"resource":"settlements"}, name="history_settlements"),
    path("history/coach-payments/", history_views.history_list, {"resource":"coach-payments"}, name="history_coach_payments"),
    path("history/coach-subscriptions/", history_views.history_list, {"resource":"coach-subscriptions"}, name="history_coach_subscriptions"),
    path("history/<str:resource>/<int:pk>/", history_views.history_detail, name="history_detail"),
    path("gym-owner-terms/", gym_owner_terms.gym_owner_terms, name="gym_owner_terms"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("", views.dashboard, name="dashboard"),

    path("users/", views.users_list, name="users_list"),
    path("users/new/", crud_views.user_create, name="user_create"),
    path("users/<int:pk>/", views.user_detail, name="user_detail"),
    path("users/<int:pk>/delete/", crud_views.user_delete, name="user_delete"),

    path("gyms/", views.gyms_list, name="gyms_list"),
    path("gyms/new/", views.gym_create, name="gym_create"),
    path("gyms/<int:pk>/", views.gym_detail, name="gym_detail"),
    path("gyms/<int:pk>/account/", gym_account, name="gym_account"),
    path("gyms/<int:pk>/account/receipts/<int:payout_id>/", payout_receipt, name="gym_payout_receipt"),
    path("weekly-payouts/", weekly_payouts, name="weekly_payouts"),
    path("gyms/<int:pk>/units/", sport_unit_views.unit_list, name="gym_units"),
    path("gyms/<int:pk>/units/activate/", sport_unit_views.unit_activate, name="gym_units_activate"),
    path("gyms/<int:pk>/units/new/", sport_unit_views.unit_edit, name="gym_unit_create"),
    path("gyms/<int:pk>/units/<int:unit_id>/", sport_unit_views.unit_edit, name="gym_unit_edit"),
    path("gyms/<int:pk>/delete/", views.gym_delete, name="gym_delete"),
    path("gyms/<int:pk>/toggle-open/", views.gym_toggle_open, name="gym_toggle_open"),
    path("gym-images/<int:pk>/delete/", views.gym_image_delete, name="gym_image_delete"),
    path("gym-peaks/<int:pk>/delete/", views.gym_peak_delete, name="gym_peak_delete"),
    path("gym-days/<int:pk>/delete/", views.gym_day_delete, name="gym_day_delete"),
    path("gym-staff/<int:pk>/edit/", views.gym_staff_edit, name="gym_staff_edit"),
    path("gym-staff/<int:pk>/delete/", views.gym_staff_delete, name="gym_staff_delete"),

    path("facilities/", crud_views.facilities_list, name="facilities_list"),
    path("facilities/new/", crud_views.facility_create, name="facility_create"),
    path("facilities/<int:pk>/", crud_views.facility_edit, name="facility_edit"),
    path("facilities/<int:pk>/delete/", crud_views.facility_delete, name="facility_delete"),

    path("categories/", crud_views.categories_list, name="categories_list"),
    path("categories/new/", crud_views.category_create, name="category_create"),
    path("categories/<int:pk>/", crud_views.category_edit, name="category_edit"),
    path("categories/<int:pk>/delete/", crud_views.category_delete, name="category_delete"),

    path("sports/", crud_views.sports_list, name="sports_list"),
    path("sports/new/", crud_views.sport_create, name="sport_create"),
    path("sports/<int:pk>/", crud_views.sport_edit, name="sport_edit"),
    path("sports/<int:pk>/delete/", crud_views.sport_delete, name="sport_delete"),

    path("coaches/", crud_views.coaches_list, name="coaches_list"),
    path("coaches/new/", crud_views.coach_create, name="coach_create"),
    path("coaches/<int:pk>/", crud_views.coach_edit, name="coach_edit"),
    path("coaches/<int:pk>/delete/", crud_views.coach_delete, name="coach_delete"),

    path("tokens/", crud_views.tokens_list, name="tokens_list"),
    path("tokens/<int:pk>/expire/", crud_views.token_expire, name="token_expire"),

    path("plans/", views.plans_list, name="plans_list"),
    path("plans/new/", views.plan_create, name="plan_create"),
    path("plans/<int:pk>/", views.plan_edit, name="plan_edit"),
    path("plans/<int:pk>/delete/", views.plan_delete, name="plan_delete"),
    path("coach-plans/", coach_plans.coach_plans_list, name="coach_plans_list"),
    path("coach-plans/new/", coach_plans.coach_plan_edit, name="coach_plan_create"),
    path("coach-plans/grant/", coach_plans.coach_plan_grant, name="coach_plan_grant"),
    path("coach-plans/<int:pk>/", coach_plans.coach_plan_edit, name="coach_plan_edit"),
    path("coach-plans/<int:pk>/delete/", coach_plans.coach_plan_delete, name="coach_plan_delete"),
    path("subscriptions/", views.subscriptions_list, name="subscriptions_list"),
    path("subscriptions/<int:pk>/cancel/", views.subscription_cancel, name="subscription_cancel"),
    path("subscriptions/grant/", owner_views.subscription_grant, name="subscription_grant"),
    path("subscriptions/<int:pk>/expire/", owner_views.subscription_expire, name="subscription_expire"),
    path("users/<int:pk>/set-password/", owner_views.user_set_password, name="user_set_password"),

    path("sliders/", owner_views.sliders_list, name="sliders_list"),
    path("sliders/new/", owner_views.slider_create, name="slider_create"),
    path("sliders/<int:pk>/", owner_views.slider_edit, name="slider_edit"),
    path("sliders/<int:pk>/delete/", owner_views.slider_delete, name="slider_delete"),

    path("reviews/", owner_views.reviews_list, name="reviews_list"),
    path("reviews/<int:pk>/delete/", owner_views.review_delete, name="review_delete"),

    path("blog/", blog_views.article_list, name="article_list"),
    path("blog/new/", blog_views.article_edit, name="article_create"),
    path("blog/<int:pk>/", blog_views.article_edit, name="article_edit"),
    path("blog/<int:pk>/delete/", blog_views.article_delete, name="article_delete"),
    path("landing/settings/", lv.landing_settings, name="landing_settings"),
    path("landing/testimonials/", lv.testimonial_list, name="testimonial_list"),
    path("landing/testimonials/new/", lv.testimonial_create, name="testimonial_create"),
    path("landing/testimonials/<int:pk>/", lv.testimonial_edit, name="testimonial_edit"),
    path("landing/testimonials/<int:pk>/delete/", lv.testimonial_delete, name="testimonial_delete"),
    path("landing/partners/", lv.partner_list, name="partner_list"),
    path("landing/partners/new/", lv.partner_create, name="partner_create"),
    path("landing/partners/<int:pk>/", lv.partner_edit, name="partner_edit"),
    path("landing/partners/<int:pk>/delete/", lv.partner_delete, name="partner_delete"),
    path("landing/requests/", lv.partnership_requests, name="partnership_requests"),
    path("landing/requests/<int:pk>/", lv.partnership_request_edit, name="partnership_request_edit"),
    path("support/", lv.support_tickets, name="support_tickets"),
    path("support/<int:pk>/", lv.support_ticket_reply, name="support_ticket_reply"),

    path("reports/", owner_views.reports, name="reports"),
    path("tickets/", views.tickets_list, name="tickets_list"),
    path("tickets/<int:pk>/", views.ticket_detail, name="ticket_detail"),
]

for kind in blog_views.LABELS:
    urlpatterns += [
        path(f"blog/{kind}/", blog_views.article_labels, {"kind": kind}, name=f"article_{kind}"),
        path(f"blog/{kind}/<int:pk>/", blog_views.article_labels, {"kind": kind}, name=f"article_{kind}_edit"),
        path(f"blog/{kind}/<int:pk>/delete/", blog_views.article_label_delete,
             {"kind": kind}, name=f"article_{kind}_delete"),
    ]
