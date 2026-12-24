import io
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings, Client
from django.urls import reverse
from PIL import Image

from gym.models import Gym, GymDayHours, GymPeakWindow, GymPrice, GymVideo, GymBanner, Sport, SportCategory
from gym_panel.models import GymStaffAccess, GymVisit


def image(name="photo.png"):
    f = io.BytesIO()
    Image.new("RGB",(32,32),"red").save(f,"PNG")
    return SimpleUploadedFile(name,f.getvalue(),content_type="image/png")


def rows(prefix, entries, initial=0):
    data = {prefix+"-TOTAL_FORMS":str(len(entries)),prefix+"-INITIAL_FORMS":str(initial)}
    for index,row in enumerate(entries):
        for key,value in row.items():
            data[f"{prefix}-{index}-{key}"] = value
    return data


class GymEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_superuser(phone_number="09990000771",password="StrongPass123")
        cls.sport = Sport.objects.create(name="تست بدنسازی",category=SportCategory.objects.create(title="تست",slug="test-editor"))
        cls.other_sport = Sport.objects.create(name="دیگری",category=cls.sport.category)
        cls.existing = User.objects.create_user(phone_number="09120000772",password="ExistingStrong123",gender="male",full_name="نام اصلی")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        settings = override_settings(MEDIA_ROOT=self.temp.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.admin)

    def payload(self, create=True):
        data = {
            "name":"باشگاه آزمایش","address":"تهران","phone":"02112345678","primary_contact":"phone",
            "gender":"both","location_input":"35.7,51.4","is_open":"on",
            "men_work_days_present":"1","men_work_days":["1","2"],"men_open_time":"08:00","men_close_time":"16:00","men_visit_price":"120000",
            "women_work_days_present":"1","women_work_days":["0","5"],"women_open_time":"13:00","women_close_time":"21:00","women_visit_price":"135000",
            "sports_present":"1","sports":[str(self.sport.pk)],"facilities_present":"1",
        }
        if create:
            data["cover_image"] = image("cover.png")
        return data

    def assert_saved(self,response):
        self.assertEqual(response.status_code,302,
                         {"gym":dict(response.context["form"].errors),
                          **{k:(response.context[k].errors,response.context[k].non_form_errors()) for k in ("day_hours","day_rates","sport_prices","videos","banners")}}
                         if response.status_code==200 else "")
        return Gym.objects.get(name="باشگاه آزمایش")

    def create(self):
        return self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),self.payload()))

    def test_create_all_structured_rows_and_optional_low_traffic(self):
        data = self.payload()
        data.update(agreed_visit_price="95000",off_peak_percent="65",off_peak_price="56000",popularity_score="9",
                    men_off_peak_price="0",men_off_peak_start_1="09:00",men_off_peak_end_1="10:00",
                    women_off_peak_price_2="89000")
        data.update(rows("day_hours",[
            {"weekday":"1","gender":"male","is_closed":"on","open_time":"","close_time":""},
            {"weekday":"0","gender":"female","open_time":"13:00","close_time":"18:00"},
        ]))
        data.update(rows("day_rates",[{"weekday":"6","gender":"female","slot":"2","start_time":"14:00","end_time":"15:00","label":"یکشنبه"}]))
        data.update(rows("sport_prices",[{"sport":str(self.sport.pk),"session_price":"150000","monthly_price":"900000","quarterly_price":"0","yearly_price":"0"}]))
        data.update(rows("videos",[{"video_url":"https://example.test/gym.mp4","title":"بازدید"}]))
        data.update(rows("banners",[{"image":image("banner.png")}]))
        data["gallery_images"]=[image("gallery-one.png"),image("gallery-two.png")]
        gym = self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),data))
        self.assertEqual(gym.men_work_days,"1,2")
        self.assertEqual(gym.women_work_days,"0,5")
        self.assertEqual(gym.men_off_peak_price,0)
        self.assertIsNone(gym.men_off_peak_price_2)
        self.assertIsNone(gym.women_off_peak_price)
        self.assertEqual(gym.women_off_peak_price_2,89000)
        self.assertEqual(gym.peak_windows.count(),2)
        self.assertTrue(gym.day_schedules.get(gender="male").is_closed)
        self.assertIsNone(gym.day_schedules.get(gender="male").open_time)
        self.assertEqual(gym.prices.get().monthly_price,900000)
        self.assertEqual(gym.videos.count(),1)
        self.assertEqual(gym.banners.count(),1)
        self.assertEqual(gym.images.count(),2)
        self.assertEqual((gym.agreed_visit_price,gym.off_peak_percent,gym.off_peak_price,gym.popularity_score),(95000,65,56000,9))
        # Existing records remain when a legacy submission omits child management data.
        self.assert_saved(self.client.post(reverse("platform_admin:gym_detail",args=[gym.pk]),self.payload(create=False)))
        gym.refresh_from_db()
        self.assertEqual(gym.banners.count(),1)
        self.assertEqual(gym.prices.count(),1)
        self.assertEqual(gym.videos.count(),1)
        self.assertEqual(gym.peak_windows.count(),2)
        self.assertEqual((gym.agreed_visit_price,gym.off_peak_percent,gym.off_peak_price,gym.popularity_score),(95000,65,56000,9))

    def test_gender_specific_days_explicit_empty_and_hidden_data_preserved(self):
        gym = self.create()
        gym.women_off_peak_price = 82000
        gym.save(update_fields=["women_off_peak_price"])
        window = GymPeakWindow.objects.create(gym=gym,gender="female",slot=1,start_time="15:00",end_time="16:00")
        historical = GymDayHours.objects.create(gym=gym,weekday=5,gender="female",open_time="13:00",close_time="20:00")
        data = self.payload(create=False)
        data.update(gender="men",men_work_days=[],women_visit_price="bogus",women_open_time="bad",women_close_time="bad",
                    women_work_days=["4"],women_off_peak_price="1")
        data.update(rows("day_hours",[{"id":str(historical.pk),"weekday":"0","gender":"male","DELETE":"on"}],initial=1))
        self.assert_saved(self.client.post(reverse("platform_admin:gym_detail",args=[gym.pk]),data))
        gym.refresh_from_db()
        self.assertEqual(gym.gender,"men")
        self.assertEqual(gym.men_work_days,"")
        self.assertEqual(gym.women_work_days,"0,5")
        self.assertEqual(gym.women_visit_price,135000)
        self.assertEqual(gym.women_off_peak_price,82000)
        historical.refresh_from_db()
        self.assertEqual((historical.weekday,historical.gender),(5,"female"))
        self.assertTrue(GymPeakWindow.objects.filter(pk=window.pk).exists())

    def test_inactive_legacy_fallback_not_lost_when_shared_schedule_changes(self):
        gym = Gym.objects.create(name="باشگاه آزمایش",address="تهران",phone="02112345678",gender="both",
                                 latitude=35.7, longitude=51.4, cover_image="legacy.png",
                                 work_days="6,0,1",open_time="08:00",close_time="16:00",
                                 men_visit_price=120000,women_visit_price=135000)
        gym.sports.add(self.sport)
        data = self.payload(create=False)
        data.update(gender="men",men_work_days=["4"],men_open_time="09:00",men_close_time="17:00")
        self.assert_saved(self.client.post(reverse("platform_admin:gym_detail",args=[gym.pk]),data))
        gym.refresh_from_db()
        self.assertEqual(gym.women_work_days,"6,0,1")
        self.assertEqual((gym.women_open_time.hour,gym.women_close_time.hour),(8,16))
        self.assertEqual(gym.men_work_days,"4")
        self.assertEqual(gym.women_visit_price,135000)

    def test_extra_blank_formsets_do_not_create_phantom_rows(self):
        data = self.payload()
        data.update(rows("day_hours",[{"weekday":"","gender":"","open_time":"","close_time":""}]))
        data.update(rows("day_rates",[{"weekday":"","gender":"male","slot":"1","start_time":"","end_time":"","label":""}]))
        data.update(rows("sport_prices",[{"sport":"","session_price":"","monthly_price":"","quarterly_price":"","yearly_price":""}]))
        data.update(rows("videos",[{"video_url":"","title":""}]))
        data.update(rows("banners",[{}]))
        gym = self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),data))
        self.assertEqual(gym.prices.count(),0)
        self.assertEqual(gym.day_schedules.count(),0)
        self.assertEqual(gym.peak_windows.count(),0)
        self.assertEqual(gym.videos.count(),0)
        self.assertEqual(gym.banners.count(),0)

    def test_invalid_child_duplicate_and_partial_rate_are_atomic(self):
        data = self.payload()
        data.update(men_off_peak_start_1="09:00",men_off_peak_price="50000")
        result = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(result.status_code,200)
        self.assertIn("men_off_peak_end_1",result.context["form"].errors)
        self.assertFalse(Gym.objects.exists())
        data = self.payload()
        row = {"weekday":"1","gender":"male","open_time":"10:00","close_time":"11:00"}
        data.update(rows("day_hours",[row,row]))
        result = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(result.status_code,200)
        self.assertFalse(Gym.objects.exists())
        data = self.payload()
        data.update(rows("sport_prices",[{"sport":str(self.other_sport.pk),"session_price":"1","monthly_price":"2","quarterly_price":"3","yearly_price":"4"}]))
        result = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(result.status_code,200)
        self.assertIn("sport",result.context["sport_prices"].forms[0].errors)
        self.assertFalse(Gym.objects.exists())

    def test_cross_slot_overlap_day_rates_and_bad_media(self):
        data = self.payload()
        data.update(men_off_peak_price="50000",men_off_peak_start_1="09:00",men_off_peak_end_1="11:00",men_off_peak_price_2="40000")
        data.update(rows("day_rates",[{"weekday":"0","gender":"male","slot":"2","start_time":"10:00","end_time":"12:00"}]))
        response = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(response.status_code,200)
        self.assertFalse(Gym.objects.exists())
        data = self.payload()
        data.update(rows("banners",[{"image":SimpleUploadedFile("fake.png",b"not an image",content_type="image/png")}]))
        self.assertEqual(self.client.post(reverse("platform_admin:gym_create"),data).status_code,200)
        self.assertFalse(Gym.objects.exists())
        data = self.payload()
        data.update(rows("videos",[{"video_url":"javascript:alert(1)","title":"invalid"}]))
        self.assertEqual(self.client.post(reverse("platform_admin:gym_create"),data).status_code,200)
        self.assertFalse(Gym.objects.exists())

    def test_tampered_formset_id_and_missing_management(self):
        gym = self.create()
        existing = GymDayHours.objects.create(gym=gym,weekday=1,gender="male",open_time="08:00",close_time="14:00")
        other = Gym.objects.create(name="دیگری",address="تهران",phone="02112345678",latitude=35.7,longitude=51.4)
        external = GymDayHours.objects.create(gym=other,weekday=1,gender="male",open_time="08:00",close_time="14:00")
        data = self.payload(create=False)
        data.update(rows("day_hours",[{"id":str(external.pk),"weekday":"1","gender":"male","open_time":"10:00","close_time":"11:00"}],initial=1))
        url = reverse("platform_admin:gym_detail",args=[gym.pk])
        self.assertEqual(self.client.post(url,data).status_code,200)
        existing.refresh_from_db(); external.refresh_from_db()
        self.assertEqual(existing.open_time.hour,8)
        self.assertEqual(external.open_time.hour,8)
        data = self.payload(create=False); data["day_hours-0-weekday"] = "1"
        self.assertEqual(self.client.post(url,data).status_code,200)
        self.assertEqual(gym.day_schedules.count(),1)

    def test_existing_staff_no_password_mutation_and_platform_admin_guard(self):
        gym = self.create()
        url = reverse("platform_admin:gym_detail",args=[gym.pk])
        data = self.payload(create=False)
        data.update(staff_phone=self.existing.phone_number,staff_full_name="Changed",staff_role="manager",staff_password="NewSecret1234")
        response = self.client.post(url,data)
        self.assertEqual(response.status_code,200)
        self.assertIn("staff_password",response.context["form"].errors)
        self.existing.refresh_from_db()
        self.assertTrue(self.existing.check_password("ExistingStrong123"))
        self.assertFalse(gym.staff_accesses.exists())
        del data["staff_password"]
        self.assert_saved(self.client.post(url,data))
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.full_name,"نام اصلی")
        self.assertTrue(self.existing.check_password("ExistingStrong123"))
        self.assertEqual(gym.staff_accesses.get().role,"manager")
        self.assertTrue(self.existing.is_staff_user)
        access = gym.staff_accesses.get()
        self.client.post(reverse("platform_admin:gym_staff_delete",args=[access.pk]))
        access.refresh_from_db()
        self.assertFalse(access.is_active)
        data["staff_phone"]=self.admin.phone_number
        self.assertEqual(self.client.post(url,data).status_code,200)
        self.assertFalse(gym.staff_accesses.filter(user=self.admin).exists())

    def test_new_staff_phone_and_password_validation(self):
        data = self.payload()
        data.update(staff_phone="+98 912 000 0773",staff_full_name="کارمند",staff_role="staff",staff_gender="male",staff_password="password")
        response = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(response.status_code,200)
        self.assertIn("staff_password",response.context["form"].errors)
        self.assertFalse(Gym.objects.exists())
        data = self.payload()
        data.update(staff_phone="+98 912 000 0773",staff_full_name="کارمند",staff_role="staff",staff_gender="male",staff_password="FreshSecretU8782!")
        gym = self.assert_saved(self.client.post(reverse("platform_admin:gym_create"),data))
        self.assertEqual(gym.staff_accesses.get().user.phone_number,"09120000773")
        self.assertTrue(gym.staff_accesses.get().user.is_staff_user)

    def test_gym_history_delete_guard_and_csrf(self):
        gym = self.create()
        visit = GymVisit.objects.create(gym=gym,source="manual",price=12345)
        url = reverse("platform_admin:gym_delete",args=[gym.pk])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(url).status_code,403)
        self.client.post(url)
        self.assertTrue(Gym.objects.filter(pk=gym.pk).exists())
        self.assertTrue(GymVisit.objects.filter(pk=visit.pk).exists())

    def test_failed_save_rolls_back_files_and_database(self):
        data = self.payload()
        data["gallery_images"] = [image("gallery.png")]
        with patch("platform_admin.gym_admin_forms.save_related",side_effect=__import__("django.core.exceptions",fromlist=["ValidationError"]).ValidationError("test rejection")):
            response = self.client.post(reverse("platform_admin:gym_create"),data)
        self.assertEqual(response.status_code,200)
        self.assertFalse(Gym.objects.exists())
        self.assertFalse(any(f.is_file() for f in Path(self.temp.name).rglob("*")))
