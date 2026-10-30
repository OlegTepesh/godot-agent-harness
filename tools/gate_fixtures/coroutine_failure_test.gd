extends GdUnitTestSuite
## A failure after an await must still be red, not "ALL PASSED".


func test_fails_after_await() -> void:
	await get_tree().process_frame
	assert_bool(false).is_true()
