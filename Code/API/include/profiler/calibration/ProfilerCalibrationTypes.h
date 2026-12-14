#pragma once
#include <vector>
#include <optional>
#include <opencv2/core/mat.hpp>
#include "../../api_global.h"
namespace mmind {
namespace eye {

/**
 * @brief The number of target planes used in calibration.
 */
constexpr int kTargetPlaneCount = 6;

/**
 * @brief The number of feature points on the calibration target.
 */
constexpr int kTargetPointCount = 8;

/**
 * @brief The number of XBiasMm on the ImageInfo.
 */
constexpr float kDefaultXBiasMm = 0.0f;

/**
 * @brief Defines the enumeration for truss robot calibration methods.
 */
enum class TrussRobotCalibMethod {
    SinglePointMethod, ///  Single-point calibration method.
    MultiPointMethod   ///  Multi-point calibration method.
};

/**
 * @brief The movement axis used for profiler calibration.
 */
enum class ProfilerMovementAxis { X, Y, Z };

// params in MultiProfilerTransform.h
extern MMIND_API_EXPORT const cv::Point3f kDefaultYAxisMoveDirVec;

/**
 * @brief Defines the calibration mode.
 */
enum class ProfilerCalibrationMode {
    Wide,  ///< The laser profilers are arranged in the Wide mode, i.e., side-by-side or in the
           ///< reversed direction.
    Angle, ///< The laser profilers are arranged in the Angle mode, i.e., in the opposite direction
           ///< or around a circle.
};

/**
 * @brief Type of width expansion.
 */
enum class WidthExpansionType { S, Z, Disorder };

/**
 * @brief Specifies the axis along which one laser profiler can rotate relative to another.
 */
enum class TargetRotateAxis { X, Y, NullAxis };

/**
 * @brief Specifies the axis along which one laser profiler can translate relative to another.
 */
enum class TargetTranslateAxis { X, Y, NullAxis };

/**
 * @brief Stores the intensity image and depth map acquired by the laser profiler.
 */
struct ProfilerImage
{
    cv::Mat depth;     ///< Depth map acquired by the laser profiler.
    cv::Mat intensity; ///< Intensity image acquired by the laser profiler.
};

/**
 * @brief Defines the dimensions of the frustums of the calibration target.
 */
struct TargetSize
{
    float targetTopLength = 30; ///< The upper base length of the frustums of the calibration target
                                ///< in millimeters (mm).
    float targetBottomLength = 60; ///< The lower base length of the frustums of the calibration
                                   ///< target in millimeters (mm).
    float targetHeight =
        15; ///< The height of the frustums of the calibration target in millimeters (mm).
};

/**
 * @brief Defines the relative position of the frustums of the calibration target.
 */
struct TargetPose
{
    float translateDistance =
        83; ///< The translate distance between two frustums in millimeters (mm).
    float rotateAngleInDegree = 0; ///< The rotation angle between two frustums in degrees.
    float rotateRadius = 0; ///< The distance from the center of rotation to the midpoint of the
                            ///< frustum's height in millimeters (mm).

    ProfilerCalibrationMode mode = ProfilerCalibrationMode::Wide; ///< The calibration mode.
    TargetTranslateAxis translateAxis =
        TargetTranslateAxis::X; ///< The axis along which one frustum is translated relative to
                                ///< another.
    TargetRotateAxis rotateAxis = TargetRotateAxis::NullAxis; ///< The axis along which one frustum
                                                              ///< is rotated relative to another.
};

/**
 * @brief Defines the configuration for each laser profiler.
 */
struct DeviceInfo
{
    float dX = 0.0235; ///< The X-axis resolution of the laser profiler.
    float dY = 0.024;  ///< The Y-axis resolution of the laser profiler.
    unsigned int downsampleX =
        10; ///< The downsampling interval in the X direction. One point will be selected for every
            ///< number of points specified by this value.
    unsigned int downsampleY =
        10; ///< The downsampling interval in the Y direction. One point will be selected for every
            ///< number of points specified by this value.
    bool moveDirSign = true; ///< The motion direction of the laser profiler, with the default value
                             ///< "true" indicates the positive direction.
    cv::Size2f roiSize = {
        0.0f,
        0.0f}; ///< The size of the region of interest (ROI), measured in pixels (default: 0x0).
    cv::Point2f roiCenter = {
        0.0f, 0.0f}; ///< The center of the ROI, measured in pixels (default: at the origin).
};

/**
 * @brief Stores the motion direction and transformation matrix used during the calibration.
 */
struct CalibResultParams
{
    cv::Point3f majorMoveDirVec = cv::Point3f(
        0.0f, 0.0f, 0.0f); ///< The motion direction of the conveyor belt holding the target object
                           ///< relative to the primary laser profiler (in 3D vector format).
    cv::Point3f minorMoveDirVec = cv::Point3f(
        0.0f, 0.0f,
        0.0f); ///< The motion direction(s) of the conveyor belt holding the target object relative
               ///< to the secondary laser profiler(s) (in 3D vector format).
    cv::Matx34f matrixRT =
        cv::Matx34f::zeros(); ///< A 3x4 transformation matrix that converts coordinates from the
                              ///< point cloud of the secondary laser profiler to the coordinate
                              ///< system of the primary laser profiler.
};

/**
 * @brief Stores the reprojection errors.
 */
struct ReprojectionError
{
    float errX = 0.0f;
    float errY = 0.0f;
    float errZ = 0.0f;
    float errNorm = 0.0f;
};

/**
 * @brief Stores the calibration errors, including the reprojection errors of the primary and
 * secondary laser profilers, as well as errors related to the dual-target planes and points.
 */
struct CalibResultErrors
{
    std::vector<ReprojectionError> majorReprojectionErr =
        std::vector<ReprojectionError>(kTargetPointCount);
    std::vector<ReprojectionError> minorReprojectionErr =
        std::vector<ReprojectionError>(kTargetPointCount);
    std::vector<float> dualPlanePlaneErr =
        std::vector<float>(kTargetPlaneCount, 0.0f); ///< Plane-to-plane calibration errors between
                                                     ///< two frustums of the calibration target.
    std::vector<float> dualPlanePointErr =
        std::vector<float>(kTargetPointCount, 0.0f); ///< Plane-to-point calibration errors between
                                                     ///< two frustums of the calibration target.
    std::vector<float> dualPointPointErr =
        std::vector<float>(kTargetPointCount, 0.0f); ///< Point-to-point calibration errors between
                                                     ///< two frustums of the calibration target.
};

/**
 * @brief Stores the calibration results and errors.
 */
struct CalibResult
{
    CalibResultParams params; ///< The motion directions and transformation matrix used in the
                              ///< calibration. See @ref CalibResultParams for details.
    CalibResultErrors reprojResidual; ///< Reprojection residual errors.
};

/**
 * @brief Parameters required for stitching.
 */
struct MultiStitchParams
{
    std::string cameraModel;    ///< The model of the laser profilers.
    DeviceInfo majorDeviceInfo; ///< The device information of the primary laser profiler.
    std::vector<DeviceInfo>
        minorDeviceInfos;  ///< The device information of the secondary laser profiler.
    TargetSize targetSize; ///< The dimensions of the frustums of the calibration target.
    std::vector<TargetPose>
        targetPoses; ///< The relative position of the frustums of the calibration target.
};

/**
 * @brief Stores the stitching results of the secondary laser profiler, including the stitched image
 * and transformation matrix.
 */
struct MinorStitchResult
{
    ProfilerImage stitchResultImage; ///< The stitched image for the secondary laser profiler.
    cv::Matx34f
        matrixRT; ///< The transformation matrix (R|T) for the secondary laser profiler.camera.
};

/**
 * @brief Stores the stitching results.
 */
struct MultiStitchResult
{
    ProfilerImage majorStitchImage;       ///< The stitched image for the primary laser profiler.
    cv::Point2i majorPixelBiasToCamCoord; ///< The bias offset of the primary laser profiler depth
                                          ///< to main profiler coordinate system.
    std::vector<MinorStitchResult>
        minorStitchResults; ///< The stitching results of the secondary laser profiler(s).
};

/**
 * @brief Stores the stitching results of the secondary laser profiler when the laser profilers are
 * arranged in the Wide mode (i.e., side-by-side or in the reversed direction), including the
 * stitched image and bias.
 */
struct MinorStitchResultZParallel
{
    ProfilerImage stitchResultImage; ///< The stitched image for the secondary laser profiler.
    cv::Point2i pixelBiasToMajor;    ///< The bias offset of the secondary laser profiler depth to
                                     ///< primary profiler depth image.
    cv::Point2i pixelBiasToCamCoord; ///< The bias offset of the secondary laser profiler depth to
                                     ///< primary profiler coordinate system.
};

/**
 * @brief The stitching results when the laser profilers are arranged in the Wide mode (i.e.,
 * side-by-side or in the reversed direction)
 */
struct MultiStitchResultZParallel
{
    ProfilerImage majorStitchImage;       ///< The stitched image for the primary laser profiler.
    cv::Point2i majorPixelBiasToCamCoord; ///< The bias offset of the primary laser profiler depth
                                          ///< to main profiler coordinate system.
    std::vector<MinorStitchResultZParallel>
        minorStitchResults; ///< The stitching results of the secondary laser profiler(s).
};

/**
 * @brief The fusion results.
 */
struct FusionResult
{
    ProfilerImage combinedImage;        ///< The fused output image.
    cv::Point2i imageBiasToMajorCamera; ///< Pixel offset relative to the major profiler's origin.
};

/**
 * @brief The corrected output result.
 */
struct TransformedImageInfo
{
    cv::Mat depth;                   ///< The corrected depth map.
    cv::Mat intensity;               ///< The corrected intensity (grayscale) image.
    cv::Point2f pixelBiasToCamCoord; ///< Pixel offset relative to the camera origin.
};

/**
 * @brief Set custom size/resolution (to prevent data loss).
 */
struct MoveDirCorrectionOptions
{
    std::optional<cv::Size> customImageSize;     ///< Custom output image size (optional).
    std::optional<cv::Point2f> customResolution; ///< Custom pixel resolution (optional).
};

/**
 * @brief Matching point pairs.
 */
struct TrussRobotCalibMatchedPoint
{
    unsigned int matchedPointID = 0; ///< ID number.
    cv::Point3f profilerPoint;       ///< Profiler coordinate point.
    cv::Point3f trussRobotPoint;     ///< TrussRobot coordinate point.
    cv::Point3f profilerCapturePosition;
};

/**
 * @brief Correction of parameters for truss robots.
 */
struct TrussRobotCorrectParams
{
    cv::Matx33f angleCorrectMatrix = cv::Matx33f::zeros();    ///< Angle error correction matrix.
    cv::Matx33f distanceCorrectMatrix = cv::Matx33f::zeros(); ///< Distance error correction matrix.
    cv::Point3f center = {0.0f, 0.0f, 0.0f}; ///< Adjust the center point machine coordinate.
    cv::Point3f bias = {0.0f, 0.0f, 0.0f};   ///< Axis X, Y, and Z offsets.
};

/**
 *@brief Truss Robot Extrinsic Params
 */
struct TrussRobotExtrinsicParams
{
    cv::Point3f profilerCalibPosition; ///< When collecting calibration data, the machine coordinate
                                       ///< of the camera's initial position.
    cv::Matx34f matrixRT; ///< The Euclidean transformation matrix for converting camera coordinates
                          ///< to machine coordinates.
    TrussRobotCorrectParams correctParams; ///< The correction transformation parameters after the
                                           ///< European transformation.
};

/**
 * @brief Truss Robot Calibration Result.
 */
struct TrussRobotCalibResult
{
    TrussRobotExtrinsicParams extrinsicParams; ///< Truss Robot Extrinsic Params
    std::vector<ReprojectionError>
        reprojectionError; ///< Camera coordinate conversion to machine coordinate: Re-projection
                           ///< error of X, Y, and Z axes.
};

/**
 * @brief Configuration parameters for truss robot calibration.
 */
struct TrussRobotCalibConfig
{
    bool isTrussRobotRightHandedCoordSystem =
        true;                     /// Whether the truss robot uses a right-handed coordinate system.
    bool useCorrectParams = true; /// Whether to apply correction parameters during calibration.
    bool isSwapXYAxis = false; /// Whether to swap the X and Y axes in the robot coordinate system.
    TrussRobotCalibMethod method =
        TrussRobotCalibMethod::MultiPointMethod; /// Calibration method used to compute the
                                                 /// transformation.
};

/**
 * @brief Represents the reference-position bias between two scans.
 */
struct RefPositionBias
{
    unsigned int groupID = 0; ///< Identifier of the scan group to which this bias belongs.
    cv::Point3f biasMm = {0.0f, 0.0f, 0.0f}; ///< X,Y and Z-axis positional offset (in millimeters).
};

/**
 * @brief Contains the target object's geometric size and pose information.
 */
struct TargetInfo
{
    TargetSize targetSize; ///< Physical dimensions of the calibration target.
    TargetPose targetPose; ///< Spatial pose of the target during calibration.
};

/**
 * @brief Configuration describing a paired-profiler calibration setup.
 */
struct DualProfilerConfig
{
    unsigned int groupID = 0;   ///< Associated scan group identifier.
    TargetInfo targetInfo;      ///< Calibration target configuration.
    DeviceInfo majorDeviceInfo; ///< Device information for the primary profiler.
    DeviceInfo minorDeviceInfo; ///< Device information for the secondary profiler.
};

/**
 * @brief Stores calibration parameters and error metrics for a dual-profiler setup.
 */
struct DualProfilerResult
{
    unsigned int groupID = 0; ///< Scan group identifier matching the configuration.
    CalibResultParams params; ///< Estimated calibration parameters.
    CalibResultErrors errors; ///< Computed calibration error metrics.
};

/**
 * @brief Parameters required for performing stitching between profilers.
 */
struct StitchParams
{
    DualProfilerConfig systemConfig; ///< Hardware and target configuration for stitching.
    DualProfilerResult calibResults; ///< Calibration results used in stitching computation.
};

/**
 * @brief Results of the movement-direction calibration for a single profiler.
 */
struct MoveDirCalibResult
{
    cv::Point3f moveDirVec = kDefaultYAxisMoveDirVec; ///< Estimated movement direction vector.
    std::vector<ReprojectionError>
        firstCaptureReprojectErr; ///< Reprojection errors of the first depth capture.
    std::vector<ReprojectionError>
        lastCaptureReprojectErr; ///< Reprojection errors of the last depth capture.
};

/**
 * @brief Configuration parameters required for single-profiler movement-direction calibration.
 */
struct MoveDirCalibConfig
{
    TargetInfo targetInfo; ///< Information about the calibration target.
    DeviceInfo deviceInfo; ///< Device information for the profiler under calibration.
};

/**
 * @brief Image information used for stitching and correction.
 */
struct ImageInfo
{
    unsigned int groupID = 0;             ///< Identifier for the image group or scan sequence.
    ProfilerImage profilerImage;          ///< The raw profiler image (depth + intensity).
    cv::Size2f roiSize = {0.0f, 0.0f};    ///< Width and height of the region of interest.
    cv::Point2f roiCenter = {0.0f, 0.0f}; ///< Center position of the region of interest.
    float xBiasMm = kDefaultXBiasMm;      ///< Default X Bias Mm.
};

} // namespace eye
} // namespace mmind
