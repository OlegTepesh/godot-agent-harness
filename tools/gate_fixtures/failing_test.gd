extends GdUnitTestSuite
## A plain failing assertion must turn the test step red.


func test_fails() -> void:
	assert_int(1 + 1).is_equal(3)
