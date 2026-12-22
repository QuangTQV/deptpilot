"""Hand-written questions that avoid the wording of the policies, plus questions they do not
answer. ``hr_docs`` questions reuse the source wording, so they cannot show whether retrieval
understands meaning. Keys are section headings of ``hr_docs.build``."""

PARAPHRASES: dict[str, str] = {
    "Phép năm": "Em ký hợp đồng dài hạn rồi thì mỗi năm được off có lương mấy hôm?",
    "Thâm niên": "Gắn bó lâu với công ty có được thêm ngày nghỉ không?",
    "Nghỉ ốm": "Bị bệnh phải ở nhà thì vẫn được trả đủ tiền trong mấy hôm?",
    "Nghỉ việc riêng": "Em sắp cưới, công ty cho nghỉ mấy hôm?",
    "Thủ tục": "Muốn xin off thì cần báo sớm cỡ nào?",
    "Giờ làm": "Mấy giờ phải có mặt ở công ty?",
    "Đi muộn": "Tới trễ hoài thì mất bao nhiêu tiền?",
    "Làm từ xa": "Em muốn ngồi nhà làm online thì một tuần được mấy bữa?",
    "Làm thêm giờ": "OT đúng dịp Tết thì trả gấp mấy?",
    "Ăn trưa": "Tiền cơm mỗi tháng công ty cho bao nhiêu?",
    "Điện thoại": "Sales có được hỗ trợ cước gọi cho khách không?",
    "Gửi xe": "Để xe máy dưới hầm có phải tự trả không?",
    "Sinh nhật": "Tới ngày em ra đời công ty có tặng gì không?",
    "Công tác phí": "Đi tỉnh gặp khách thì mỗi ngày được bao nhiêu để ăn uống, đi lại?",
    "Khách sạn": "Ngủ lại khi đi tỉnh thì được đặt chỗ giá cao nhất là mấy?",
    "Vé máy bay": "Đi xa cỡ nào thì mới được bay?",
    "Tạm ứng": "Muốn lấy tiền trước để đi gặp khách ở tỉnh thì xin khi nào?",
    "Khám sức khỏe": "Khi nào công ty cho đi kiểm tra tổng quát ở bệnh viện?",
    "Đào tạo": "Em muốn học thêm một lớp chuyên môn thì công ty chi được bao nhiêu?",
    "Thiết bị": "Laptop cũ quá rồi, chừng nào được đổi?",
    "Thưởng giới thiệu": "Rủ bạn vào làm chung thì được gì?",
    "Lương tháng 13": "Thưởng cuối năm khi nào về tài khoản?",
    "Thử việc": "Người mới vào phải chờ bao lâu mới được nhận chính thức?",
    "Nghỉ việc": "Em tính nhảy việc thì phải nói với công ty sớm cỡ nào?",
}

UNANSWERABLE: list[str] = [
    "Công ty có cho vay mua nhà không?",
    "Có được mang thú cưng đến văn phòng không?",
    "Mật khẩu wifi của khách là gì?",
    "Cổ phiếu thưởng cho nhân viên được tính thế nào?",
    "Công ty có nhà trẻ cho con nhân viên không?",
    "Ai là giám đốc tài chính hiện nay?",
    "Quy định mặc đồng phục vào thứ Hai ra sao?",
    "Công ty hỗ trợ học phí cho con nhân viên bao nhiêu?",
    "Phòng gym của tòa nhà mở cửa lúc mấy giờ?",
    "Bảo hiểm có chi trả cho nha khoa thẩm mỹ không?",
]
